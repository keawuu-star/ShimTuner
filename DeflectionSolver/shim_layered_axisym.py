# -*- coding: utf-8 -*-
"""Axisymmetric layered Mindlin shell used as an optimization fast path.

The class intentionally mirrors the public surface of
``shim_layered.LayeredStack`` so the existing flow-coupling loop can use it
without special cases.  Each layer has three DOF per radial node:
``(u_r, w, phi_r)``.  Ring pressure is integrated with ``2*pi*r`` and
interlayer contact remains frictionless (mu=0) via a relative penalty and an
active set.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve, splu

from shim_physics_core import (STEEL_7C27MO2_E, STEEL_7C27MO2_NU,
                               ShimLayer)

KSHEAR = 5.0 / 6.0
_TOL_GAP = 1e-12
_GP = 1.0 / np.sqrt(3.0)
_GAUSS = ((-_GP, 0.5), (_GP, 0.5))


def _triple(layer):
    if isinstance(layer, dict):
        return (float(layer["d_in_mm"]), float(layer["d_out_mm"]),
                float(layer["t_mm"]))
    try:
        return (float(layer.d_in_mm), float(layer.d_out_mm),
                float(layer.t_mm))
    except AttributeError:
        return tuple(float(v) for v in layer)


class AxisymmetricLayeredStack:
    """Radial 1D layered vK Mindlin shell with normal contact."""

    kernel = "axisymmetric"

    def __init__(self, layers: Sequence[ShimLayer],
                 E: float = STEEL_7C27MO2_E,
                 nu: float = STEEL_7C27MO2_NU,
                 n_elem_base_radial: int = 40,
                 clamp_radius_mm: float | None = None,
                 contact_alpha: float = 1.0e6,
                 max_outer_iter: int = 20,
                 nl: bool = False,
                 load_layer: int = 0):
        self.layers = [l if isinstance(l, ShimLayer) else ShimLayer(*_triple(l))
                       for l in layers]
        if not self.layers:
            raise ValueError("至少需要一片阀片")
        for layer in self.layers:
            layer.validate()
        self.E = float(E)
        self.nu = float(nu)
        self.nl = bool(nl)
        self.contact_alpha = float(contact_alpha)
        self.max_outer_iter = int(max_outer_iter)
        self.load_layer = int(load_layer)
        if not (0 <= self.load_layer < len(self.layers)):
            raise ValueError("load_layer 超出层数范围")

        clamp_mm = (clamp_radius_mm if clamp_radius_mm is not None
                    else min(l.d_in_mm for l in self.layers) / 2.0)
        self.clamp_m = clamp_mm * 1e-3
        self._build_mesh(int(n_elem_base_radial))
        self._build_layers()
        self._build_contact()
        self._prep = None
        self._K_elastic = None
        self._dof_scale_free = None
        self._lu = None
        self._lu_key = None
        self._active_guess = None
        self.active = np.zeros(self.n_pairs, dtype=bool)
        self._gap = np.zeros(self.n_pairs)
        self.u = np.zeros(self.n_dof)
        self.f_unit = np.zeros(self.n_dof)
        self.p_last = 0.0
        self.info: dict[str, Any] = {}
        self.n_theta = 1
        self.sector = 1
        self.mesh = dict(n_r=self.n_r, n_nodes=self.n_r, n_theta=1,
                         clamp_radius_mm=clamp_mm, n_cell_r=self.n_r - 1)

    # ---------------- mesh / layers ----------------
    def _build_mesh(self, n_base: int):
        if n_base < 1:
            raise ValueError("n_elem_base_radial 必须 >= 1")
        pts = sorted({self.clamp_m, *[l.a_m for l in self.layers],
                      *[l.b_m for l in self.layers]})
        pts = [r for r in pts if r >= self.clamp_m - 1e-12]
        if pts[0] > self.clamp_m + 1e-12:
            pts.insert(0, self.clamp_m)
        h_max = max((pts[-1] - self.clamp_m) / n_base, 1e-9)
        nodes = [float(pts[0])]
        for r0, r1 in zip(pts[:-1], pts[1:]):
            if r1 <= r0 + 1e-15:
                continue
            n = max(1, int(np.ceil((r1 - r0) / h_max)))
            nodes.extend(np.linspace(r0, r1, n + 1)[1:].tolist())
        self.r_nodes = np.asarray(nodes, dtype=float)
        self.n_r = len(self.r_nodes)
        self.n_cell_r = self.n_r - 1
        self.rmid = 0.5 * (self.r_nodes[:-1] + self.r_nodes[1:])
        self.le = np.diff(self.r_nodes)
        self.area_e = np.pi * (self.r_nodes[1:] ** 2
                               - self.r_nodes[:-1] ** 2)
        self.clamp_node = int(np.argmin(np.abs(
            self.r_nodes - self.clamp_m)))

    def _build_layers(self):
        self.loc, self.ldof, self.elem_i = [], [], []
        self.offset = [0]
        self.D_i, self.A_i, self.S_i = [], [], []
        G = self.E / (2.0 * (1.0 + self.nu))
        for layer in self.layers:
            r_in = max(self.clamp_m, layer.a_m)
            active_r = np.where(
                (self.r_nodes >= r_in - 1e-12)
                & (self.r_nodes <= layer.b_m + 1e-12))[0]
            if active_r.size < 2:
                raise ValueError(
                    f"层 Ø{layer.d_out_mm:g} 在夹持区外没有可用径向节点")
            loc = np.full(self.n_r, -1, dtype=np.int64)
            loc[active_r] = np.arange(active_r.size)
            self.loc.append(loc)
            ld = np.full((self.n_r, 3), -1, dtype=np.int64)
            base = self.offset[-1]
            ld[loc >= 0] = (base
                            + 3 * loc[loc >= 0, None]
                            + np.arange(3)[None, :])
            self.ldof.append(ld)
            self.offset.append(base + 3 * active_r.size)
            keep = np.where(
                (self.rmid >= r_in - 1e-12)
                & (self.rmid <= layer.b_m + 1e-12))[0]
            if keep.size == 0:
                raise ValueError(
                    f"层 Ø{layer.d_out_mm:g} 没有可用径向单元")
            self.elem_i.append(keep)
            t = layer.t_mm * 1e-3
            self.D_i.append(self.E * t ** 3
                            / (12.0 * (1.0 - self.nu ** 2)))
            self.A_i.append(self.E * t / (1.0 - self.nu ** 2))
            self.S_i.append(KSHEAR * G * t)
        self.n_dof = int(self.offset[-1])
        self.n_theta_nodes = 1
        self.nodes_i = [np.where(loc >= 0)[0] for loc in self.loc]
        clamped = []
        for i, layer in enumerate(self.layers):
            r_in = max(self.clamp_m, layer.a_m)
            ir = int(np.argmin(np.abs(self.r_nodes - r_in)))
            ids = self.ldof[i][ir]
            clamped.append(ids[ids >= 0])
        self.clamped = (np.concatenate(clamped) if clamped
                        else np.asarray([], dtype=np.int64))
        self.free = np.ones(self.n_dof, dtype=bool)
        self.free[self.clamped] = False
        self.rmap = np.full(self.n_dof, -1, dtype=np.int64)
        self.rmap[self.free] = np.arange(int(self.free.sum()))
        self.dof_rep = np.arange(self.n_dof, dtype=np.int64)
        self.dof_rep[self.clamped] = -1

    def _build_contact(self):
        area = np.zeros(self.n_r)
        for e, a in enumerate(self.area_e):
            area[e] += 0.5 * a
            area[e + 1] += 0.5 * a
        self.area_node = area
        ct, cb, pairs_area = [], [], []
        for i in range(len(self.layers) - 1):
            common = np.where((self.loc[i] >= 0)
                              & (self.loc[i + 1] >= 0))[0]
            for j in (i, i + 1):
                r_in = max(self.clamp_m, self.layers[j].a_m)
                jc = int(np.argmin(np.abs(self.r_nodes - r_in)))
                common = common[common != jc]
            for ir in common:
                ct.append(self.ldof[i][ir, 1])
                cb.append(self.ldof[i + 1][ir, 1])
                pairs_area.append(area[ir])
        self.ct = np.asarray(ct, dtype=np.int64)
        self.cb = np.asarray(cb, dtype=np.int64)
        self.carea = np.asarray(pairs_area, dtype=float)
        self.n_pairs = len(self.ct)
        self.cw = np.zeros(self.n_pairs)

    # ---------------- precomputation ----------------
    def _build_prep(self):
        if self._prep is not None:
            return self._prep
        self._prep = []
        for i in range(len(self.layers)):
            elems = self.elem_i[i]
            r0, r1 = self.r_nodes[elems], self.r_nodes[elems + 1]
            le = r1 - r0
            rec = dict(e=elems, r0=r0, r1=r1, le=le, gauss=[])
            for xi, wg in _GAUSS:
                N = np.full((len(elems), 2), 0.5 * (1.0 - xi))
                N[:, 1] = 0.5 * (1.0 + xi)
                dN = np.stack([np.full_like(le, -1.0 / le),
                               np.full_like(le, 1.0 / le)], axis=1)
                r = r0 + 0.5 * (xi + 1.0) * le
                jw = 0.5 * le * wg * 2.0 * np.pi * r
                Bm = np.zeros((len(elems), 2, 6))
                Bb = np.zeros((len(elems), 2, 6))
                Bs = np.zeros((len(elems), 1, 6))
                for a in range(2):
                    Bm[:, 0, 3 * a] = dN[:, a]
                    Bm[:, 1, 3 * a] = N[:, a] / r
                    Bb[:, 0, 3 * a + 2] = dN[:, a]
                    Bb[:, 1, 3 * a + 2] = N[:, a] / r
                    Bs[:, 0, 3 * a + 1] = dN[:, a]
                    Bs[:, 0, 3 * a + 2] = -N[:, a]
                rec["gauss"].append(dict(N=N, dN=dN, r=r, jw=jw,
                                         Bm=Bm, Bb=Bb))
            # One-point reduced integration for transverse shear.
            N0 = np.array([0.5, 0.5])
            dN0 = np.stack([-1.0 / le, 1.0 / le], axis=1)
            r0g = 0.5 * (r0 + r1)
            jw0 = le * 2.0 * np.pi * r0g
            Bs = np.zeros((len(elems), 1, 6))
            for a in range(2):
                Bs[:, 0, 3 * a + 1] = dN0[:, a]
                Bs[:, 0, 3 * a + 2] = -N0[a]
            rec["shear"] = dict(Bs=Bs, jw=jw0)
            self._prep.append(rec)
        return self._prep

    def _load_elems(self):
        i = self.load_layer
        layer = self.layers[i]
        r_in = max(self.clamp_m, layer.a_m)
        e = self.elem_i[i]
        return e[(self.rmid[e] >= r_in - 1e-12)
                 & (self.rmid[e] <= layer.b_m + 1e-12)]

    # ---------------- load ----------------
    def set_pressure(self, pressure):
        """Assemble a ring pressure ``pressure(r, theta)`` for ``solve(1)``."""
        i = self.load_layer
        prep = self._build_prep()[i]
        allowed = set(int(e) for e in self._load_elems())
        f = np.zeros(self.n_dof)
        for gi, gp in enumerate(prep["gauss"]):
            elems = prep["e"]
            mask = np.array([int(e) in allowed for e in elems], dtype=bool)
            r = gp["r"]
            p = np.asarray(pressure(r, np.zeros_like(r)), dtype=float)
            if p.ndim == 0:
                p = np.full(r.shape, float(p))
            if p.shape != r.shape:
                raise ValueError("pressure() 返回值形状必须与 r 一致")
            for a in range(2):
                dofs = self.ldof[i][elems + a, 1]
                vals = gp["jw"] * gp["N"][:, a] * p
                ok = mask & (dofs >= 0)
                np.add.at(f, dofs[ok], vals[ok])
        self.f_unit = f
        return f

    # ---------------- assembly ----------------
    def _elastic_K(self):
        if self._K_elastic is None:
            _, K, _, _ = self._assemble(U=None, p=0.0,
                                        want_K=True, active=None,
                                        linear_only=True)
            self._K_elastic = K.tocsc()
            diag = np.abs(self._K_elastic.diagonal())
            hi = float(diag.max()) if diag.size else 1.0
            self._dof_scale_free = np.sqrt(np.maximum(
                diag, max(hi * 1e-12, 1e-30)))
            cmax = float(self.carea.max()) if self.carea.size else 1.0
            self.cw = (self.contact_alpha * hi
                       * self.carea / max(cmax, 1e-30))
        return self._K_elastic

    def _contact_K(self, active):
        act = np.where(active)[0]
        if act.size == 0:
            return None
        nt = self.rmap[self.ct[act]]
        nb = self.rmap[self.cb[act]]
        ok = (nt >= 0) & (nb >= 0)
        if not np.any(ok):
            return None
        nt, nb, kk = nt[ok], nb[ok], self.cw[act][ok]
        nf = int(self.free.sum())
        return coo_matrix((
            np.concatenate([kk, -kk, -kk, kk]),
            (np.concatenate([nt, nt, nb, nb]),
             np.concatenate([nt, nb, nt, nb])),
        ), shape=(nf, nf)).tocsc()

    def _assemble(self, U, p, want_K=True, active=None, linear_only=False):
        if active is None:
            active = self.active
        nd = self.n_dof
        f_int = np.zeros(nd)
        rows, cols, vals = [], [], []
        nonlinear = bool(self.nl and not linear_only)
        Amat = np.array([[1.0, self.nu], [self.nu, 1.0]])
        if linear_only:
            empty = np.zeros(self.n_pairs, dtype=bool)
            active = empty
        uvec = np.zeros(nd) if U is None else np.asarray(U, dtype=float)
        for i, layer in enumerate(self.layers):
            A, D, S = self.A_i[i], self.D_i[i], self.S_i[i]
            prep = self._build_prep()[i]
            elems = prep["e"]
            conn = np.stack([self.ldof[i][elems],
                             self.ldof[i][elems + 1]], axis=1).reshape(-1, 6)
            ue = uvec[conn]
            Ke = np.zeros((len(elems), 6, 6))
            fe = np.zeros((len(elems), 6))
            for gp in prep["gauss"]:
                N, dN, jw = gp["N"], gp["dN"], gp["jw"]
                Bm_eps = gp["Bm"].copy()
                Bm_jac = gp["Bm"].copy()
                wp = np.sum(dN * ue[:, 1::3], axis=1)
                if nonlinear:
                    for a in range(2):
                        Bm_eps[:, 0, 3 * a + 1] = 0.5 * wp * dN[:, a]
                        Bm_jac[:, 0, 3 * a + 1] = wp * dN[:, a]
                eps = np.einsum("mij,mj->mi", Bm_eps, ue)
                Nmem = np.einsum("ij,mj->mi", Amat, eps) * A
                Bb = gp["Bb"]
                kap = np.einsum("mij,mj->mi", Bb, ue)
                Mom = np.einsum("ij,mj->mi", Amat, kap) * D
                fe += (np.einsum("mji,mj->mi", Bm_jac, Nmem)
                       + np.einsum("mji,mj->mi", Bb, Mom)
                       ) * jw[:, None]
                if want_K:
                    Ke += jw[:, None, None] * (
                        A * np.einsum("mji,jk,mkl->mil",
                                      Bm_jac, Amat, Bm_jac)
                        + D * np.einsum("mji,jk,mkl->mil",
                                        Bb, Amat, Bb))
                    if nonlinear:
                        Gw = np.zeros((len(elems), 2, 6))
                        for a in range(2):
                            Gw[:, 0, 3 * a + 1] = dN[:, a]
                        for m in range(len(elems)):
                            Ke[m] += jw[m] * Nmem[m, 0] * (
                                Gw[m].T @ Gw[m])
            sh = prep["shear"]
            gam = np.einsum("mij,mj->mi", sh["Bs"], ue)
            fe += sh["jw"][:, None] * S * np.einsum(
                "mji,mj->mi", sh["Bs"], gam)
            if want_K:
                Ke += (S * sh["jw"][:, None, None]
                       * np.einsum("mji,mjk->mik", sh["Bs"], sh["Bs"]))
            rep = self.dof_rep[conn].ravel()
            ok = rep >= 0
            np.add.at(f_int, rep[ok], fe.ravel()[ok])
            if want_K:
                idx = self.rmap[conn]
                keep = ((idx[:, :, None] >= 0)
                        & (idx[:, None, :] >= 0))
                I = np.broadcast_to(idx[:, :, None], Ke.shape)[keep]
                J = np.broadcast_to(idx[:, None, :], Ke.shape)[keep]
                rows.append(I)
                cols.append(J)
                vals.append(Ke[keep])

        f_ext = p * self.f_unit
        act = np.where(active)[0]
        if act.size:
            gg = uvec[self.ct[act]] - uvec[self.cb[act]]
            rt = self.dof_rep[self.ct[act]]
            rb = self.dof_rep[self.cb[act]]
            ok = (rt >= 0) & (rb >= 0)
            np.add.at(f_int, rt[ok], self.cw[act][ok] * gg[ok])
            np.add.at(f_int, rb[ok], -self.cw[act][ok] * gg[ok])
        r = (f_int - f_ext)[self.free]
        if not want_K:
            return r, None, f_int, f_ext
        if act.size:
            nt = self.rmap[self.ct[act]]
            nb = self.rmap[self.cb[act]]
            ok = (nt >= 0) & (nb >= 0)
            nt, nb, kk = nt[ok], nb[ok], self.cw[act][ok]
            rows.append(np.concatenate([nt, nt, nb, nb]))
            cols.append(np.concatenate([nt, nb, nt, nb]))
            vals.append(np.concatenate([kk, -kk, -kk, kk]))
        nf = int(self.free.sum())
        K = coo_matrix((np.concatenate(vals),
                        (np.concatenate(rows), np.concatenate(cols))),
                       shape=(nf, nf)).tocsc()
        return r, K, f_int, f_ext

    # ---------------- solve ----------------
    def _scaled_solve(self, K, r):
        d = self._dof_scale_free
        if d is None:
            raise RuntimeError("弹性尺度尚未建立")
        inv = 1.0 / d
        Ks = K.multiply(inv[:, None]).multiply(inv[None, :]).tocsc()
        ys = spsolve(Ks, inv * r)
        return inv * ys

    def _scaled_lu_solve(self, K, r, key):
        d = self._dof_scale_free
        if d is None:
            raise RuntimeError("弹性尺度尚未建立")
        inv = 1.0 / d
        if self._lu is None or self._lu_key != key:
            Ks = K.multiply(inv[:, None]).multiply(inv[None, :]).tocsc()
            self._lu = splu(Ks)
            self._lu_key = key
        return inv * self._lu.solve(inv * r)

    def solve(self, p_target: float, n_steps: int = 6, tol: float = 1e-6,
              max_iter: int = 30, U0=None):
        if not self.nl:
            return self._solve_linear(p_target)
        return self._solve_nonlinear(p_target, n_steps, tol, max_iter, U0)

    def _initial_active(self):
        if (self._active_guess is not None
                and self._active_guess.shape == (self.n_pairs,)):
            return self._active_guess.copy()
        return np.ones(self.n_pairs, dtype=bool)

    def _linear_contact_guess(self, p):
        """Use the inexpensive linear model to seed the nonlinear active set."""
        if self.n_pairs == 0:
            return np.zeros(0, dtype=bool)
        active = np.ones(self.n_pairs, dtype=bool)
        K_el = self._elastic_K()
        f_red = (p * self.f_unit)[self.free]
        for _ in range(self.max_outer_iter):
            Kc = self._contact_K(active)
            K = K_el if Kc is None else (K_el + Kc).tocsc()
            du = self._scaled_solve(K, f_red)
            full = np.zeros(self.n_dof)
            full[self.free] = du
            new = (full[self.cb] - full[self.ct]) <= _TOL_GAP
            if np.array_equal(new, active):
                return new
            active = new
        return active

    def _solve_linear(self, p):
        K_el = self._elastic_K()
        active = self._initial_active()
        f_red = (p * self.f_unit)[self.free]
        for it in range(self.max_outer_iter):
            Kc = self._contact_K(active)
            K = K_el if Kc is None else (K_el + Kc).tocsc()
            key = np.packbits(active).tobytes() if active.size else b""
            du = self._scaled_lu_solve(K, f_red, key)
            self.u = np.zeros(self.n_dof)
            self.u[self.free] = du
            if self.n_pairs == 0:
                break
            gaps = self.u[self.cb] - self.u[self.ct]
            new = gaps <= _TOL_GAP
            if np.array_equal(new, active):
                break
            active = new
        self.active = active
        self._active_guess = active.copy()
        self._gap = (self.u[self.cb] - self.u[self.ct]
                     if self.n_pairs else np.zeros(0))
        self.p_last = float(p)
        self.info = dict(n_outer=it + 1, n_active=int(active.sum()),
                         n_pairs=self.n_pairs,
                         penetration_max=float(max(
                             0.0, -self._gap.min()) if self._gap.size else 0.0))
        return self.info

    def _newton(self, U, p, active, max_iter, tol):
        r, K, _, f_ext = self._assemble(U, p, True, active)
        ref = float(np.linalg.norm(f_ext[self.free]))
        if ref == 0.0:
            return True, U, 0
        nnewton = 0
        for it in range(1, max_iter + 1):
            rn = float(np.linalg.norm(r))
            if rn <= tol * ref:
                return True, U, nnewton
            try:
                du = self._scaled_solve(K, -r)
            except Exception:
                return False, U, nnewton
            if not np.all(np.isfinite(du)):
                return False, U, nnewton
            U = U.copy()
            U[self.free] += du
            nnewton += 1
            if self.n_pairs:
                gaps = U[self.cb] - U[self.ct]
                new_active = gaps <= _TOL_GAP
                if not np.array_equal(new_active, active):
                    active[:] = new_active
            r, K, _, _ = self._assemble(U, p, True, active)
            if not np.all(np.isfinite(r)):
                return False, U, nnewton
        return False, U, nnewton

    def _solve_nonlinear(self, p_target, n_steps=6, tol=1e-6,
                         max_iter=30, U0=None):
        self._elastic_K()
        U = (np.zeros(self.n_dof) if U0 is None
             else np.array(U0, dtype=float, copy=True))
        active = (self._initial_active() if self._active_guess is not None
                  else self._linear_contact_guess(p_target))
        p_cur = 0.0
        step = p_target / max(1, n_steps)
        total_newton = 0
        n_steps_done = 0
        while p_cur < p_target - 1e-12 * abs(p_target):
            step = min(step, p_target - p_cur)
            ok, U_new, nit = self._newton(
                U, p_cur + step, active, max_iter, tol)
            total_newton += nit
            if ok:
                for _ in range(self.max_outer_iter):
                    gaps = (U_new[self.cb] - U_new[self.ct]
                            if self.n_pairs else active)
                    new = gaps <= _TOL_GAP if self.n_pairs else active
                    if np.array_equal(new, active):
                        break
                    active = new
                    ok2, U_new, nit2 = self._newton(
                        U_new, p_cur + step, active, max_iter, tol)
                    total_newton += nit2
                    if not ok2:
                        ok = False
                        break
                if ok:
                    U = U_new
                    p_cur += step
                    n_steps_done += 1
                    step = min(step * 1.6,
                               (p_target / max(1, n_steps)) * 4.0)
                    continue
            step *= 0.5
            if step < 1e-9 * max(abs(p_target), 1.0):
                raise RuntimeError(
                    f"轴对称载荷步进停滞于 p={p_cur/1e6:.4f} MPa")
        self.u = U
        self.active = active
        self._active_guess = active.copy()
        self._gap = (U[self.cb] - U[self.ct]
                     if self.n_pairs else np.zeros(0))
        self.p_last = float(p_target)
        self.info = dict(n_outer=n_steps_done, n_newton=total_newton,
                         n_active=int(active.sum()), n_pairs=self.n_pairs,
                         penetration_max=float(max(
                             0.0, -self._gap.min()) if self._gap.size else 0.0))
        return self.info

    # ---------------- outputs / diagnostics ----------------
    def w_matrix(self, i: int):
        w = np.zeros(self.n_r)
        ok = self.loc[i] >= 0
        w[ok] = self.u[self.ldof[i][ok, 1]]
        return w[:, None]

    def profile(self, i: int, p: float | None = None):
        if p is not None:
            self.solve(p)
        w = self.w_matrix(i)[:, 0]
        ok = self.loc[i] >= 0
        return self.r_nodes[ok], w[ok]

    def tip_deflections(self):
        out = []
        for i, layer in enumerate(self.layers):
            ir = int(np.argmin(np.abs(self.r_nodes - layer.b_m)))
            out.append(float(self.w_matrix(i)[ir, 0]))
        return np.asarray(out)

    def contact_state(self):
        pressure = -self.cw * self._gap
        return dict(ct=self.ct, cb=self.cb, gap=self._gap,
                    active=self.active, pressure=pressure,
                    force=pressure * self.carea, area=self.carea,
                    stiffness=self.cw)

    def tangent_fd_check(self, U=None, p=1.0, eps=1e-9):
        if U is None:
            U = self.u
        active = self.active
        r0, _, _, _ = self._assemble(U, p, False, active)
        _, K, _, _ = self._assemble(U, p, True, active)
        rng = np.random.default_rng(0)
        du = np.zeros(self.n_dof)
        du[self.free] = rng.normal(0.0, eps, int(self.free.sum()))
        r1, _, _, _ = self._assemble(U + du, p, False, active)
        fd = r1 - r0
        kd = K @ du[self.free]
        return float(np.max(np.abs(fd - kd))
                     / max(np.max(np.abs(kd)), 1e-30))


__all__ = ["AxisymmetricLayeredStack", "KSHEAR"]
