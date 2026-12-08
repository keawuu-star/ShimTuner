'use strict';

/**
 * 模型实验台：从后端 /api/models 读取统一模型目录，选择载荷/流通/力/内核
 * 组合，在当前活塞/油液/阀片/迭代设置下对多个方案跑同一工况并排对比。
 *
 * 设计约束：
 * - 只读主面板输入，不修改主面板；点“应用所选组合”才写回。
 * - 模型清单与参数契约由 model_registry.py 单一来源提供。
 */
(function () {
  const lab = {
    catalog: null,
    models: new Map(),
    variants: [],
    running: false,
  };

  const $id = (id) => document.getElementById(id);
  const appState = () => (typeof state !== 'undefined' ? state : null);
  const CATS = ['load', 'flow', 'force', 'kernel'];
  const SELECT_IDS = {
    load: 'labLoad', flow: 'labFlow', force: 'labForce', kernel: 'labKernel',
  };
  const SHORT = {
    legacy_full_land: '全环带', paper_annulus: '论文环', ports: '窗口',
    port_ring: '等面积环', min_normal: '最小法向', curtain: '帘幕',
    paper_perimeter: '整圈外缘', dp_effective: 'Δp·A', paper_chambers: '腔室压力(兼容)', pressure_drop_sum: '压降叠加',
    layered2d: '分层2D', axisymmetric: '轴对称', auto: '自动',
  };

  document.addEventListener('DOMContentLoaded', wire);

  function wire() {
    $id('labClose')?.addEventListener('click', close);
    $id('labAdd')?.addEventListener('click', addCurrent);
    $id('labRun')?.addEventListener('click', runAll);
    $id('labApply')?.addEventListener('click', applyCurrent);
    $id('modelLabOverlay')?.addEventListener('click', (event) => {
      if (event.target === $id('modelLabOverlay')) close();
    });
    for (const cat of CATS) {
      $id(SELECT_IDS[cat])?.addEventListener('change', refreshDescription);
    }
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !$id('modelLabOverlay')?.classList.contains('hidden')) {
        close();
      }
    });
  }

  function open() {
    const overlay = $id('modelLabOverlay');
    if (!overlay) return;
    overlay.classList.remove('hidden');
    overlay.setAttribute('aria-hidden', 'false');
    if ($id('labV')) $id('labV').value = Number($id('itV')?.value || 0.4);
    ensureCatalog().catch((err) => setStatus(`目录加载失败：${err.message || err}`, true));
  }

  function close() {
    const overlay = $id('modelLabOverlay');
    if (!overlay) return;
    overlay.classList.add('hidden');
    overlay.setAttribute('aria-hidden', 'true');
  }

  async function ensureCatalog() {
    if (lab.catalog) return lab.catalog;
    const base = appState()?.baseUrl;
    if (!base) throw new Error('后端尚未就绪');
    const res = await fetch(`${base}/api/models`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    lab.catalog = data;
    lab.models.clear();
    for (const category of data.categories || []) {
      for (const model of category.models || []) {
        lab.models.set(model.id, model);
      }
    }
    for (const cat of CATS) fillSelect(cat);
    renderPresets(data.recommended || []);
    if (!lab.variants.length) {
      for (const preset of (data.recommended || []).slice(0, 2)) {
        addVariantFromPreset(preset);
      }
      renderVariants();
    }
    refreshDescription();
    $id('labSub').textContent =
      `模型目录 v${data.catalog_version} · 默认 ${data.defaults?.load || '-'} / `
      + `${data.defaults?.flow || '-'} / ${data.defaults?.force || '-'}`;
    return data;
  }

  function fillSelect(cat) {
    const el = $id(SELECT_IDS[cat]);
    if (!el) return;
    const category = (lab.catalog?.categories || []).find((c) => c.id === cat);
    el.replaceChildren();
    for (const model of category?.models || []) {
      const opt = document.createElement('option');
      opt.value = model.id;
      opt.textContent = model.label;
      opt.title = model.summary || '';
      el.appendChild(opt);
    }
    if (lab.catalog?.defaults?.[cat]) el.value = lab.catalog.defaults[cat];
  }

  function selection() {
    return {
      load: $id('labLoad')?.value || 'legacy_full_land',
      flow: $id('labFlow')?.value || 'min_normal',
      force: $id('labForce')?.value || 'pressure_drop_sum',
      kernel: $id('labKernel')?.value || 'layered2d',
    };
  }

  function model(id) { return lab.models.get(id); }

  function short(id) { return SHORT[id] || id; }

  function comboLabel(sel) {
    return `${short(sel.load)} / ${short(sel.flow)} / ${short(sel.force)} / ${short(sel.kernel)}`;
  }

  function refreshDescription() {
    const sel = selection();
    const lines = [];
    for (const cat of CATS) {
      const m = model(sel[cat]);
      if (!m) continue;
      lines.push(`${m.category_label || cat}：${m.summary || m.label}`);
    }
    const desc = $id('labDesc');
    if (desc) desc.textContent = lines.join('\n');
    const hint = $id('labHint');
    if (hint && (sel.load === 'paper_annulus' || sel.load === 'port_ring')) {
      hint.textContent = '提示：paper_annulus / port_ring 需要等效承压面积 As；'
        + '请在主面板“等效承压面积 As”中填写后再运行。';
    } else if (hint) {
      hint.textContent = '使用当前活塞/油液/阀片堆叠和迭代设置；运行不会修改主界面。';
    }
  }

  function renderPresets(recommended) {
    const box = $id('labPresets');
    if (!box) return;
    box.replaceChildren();
    for (const preset of recommended) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lab-preset';
      btn.textContent = preset.label;
      btn.title = preset.description || comboLabel(preset);
      btn.addEventListener('click', () => {
        addVariantFromPreset(preset);
        renderVariants();
      });
      box.appendChild(btn);
    }
  }

  function addVariantFromPreset(preset) {
    addVariant({
      id: preset.id || `v${Date.now()}`,
      label: preset.label || comboLabel(preset),
      load: preset.load, flow: preset.flow,
      force: preset.force, kernel: preset.kernel || 'layered2d',
    });
  }

  function addCurrent() {
    const sel = selection();
    addVariant({
      id: `v${Date.now()}${lab.variants.length}`,
      label: comboLabel(sel),
      ...sel,
    });
    renderVariants();
  }

  function addVariant(variant) {
    if (!variant.load || !variant.flow || !variant.force) return;
    const key = `${variant.load}|${variant.flow}|${variant.force}|${variant.kernel}`;
    if (lab.variants.some((v) => v.key === key)) return;
    if (lab.variants.length >= 6) {
      setStatus('最多同时对比 6 个方案，请先移除一个', true);
      return;
    }
    lab.variants.push({ ...variant, key });
    if ($id('labStatus')) $id('labStatus').textContent = `已加入 ${lab.variants.length} 个方案`;
  }

  function renderVariants() {
    const box = $id('labVariants');
    if (!box) return;
    box.replaceChildren();
    if (!lab.variants.length) {
      const empty = document.createElement('p');
      empty.className = 'fem-hint';
      empty.textContent = '尚未加入方案；从上方选择后点“加入对比”，或点预置标签。';
      box.appendChild(empty);
      return;
    }
    lab.variants.forEach((variant, index) => {
      const row = document.createElement('div');
      row.className = 'lab-variant';
      const name = document.createElement('span');
      name.className = 'lab-v-name';
      name.textContent = `${index + 1}. ${variant.label}`;
      const meta = document.createElement('span');
      meta.className = 'lab-v-meta';
      meta.textContent = `${short(variant.load)} / ${short(variant.flow)} / ${short(variant.force)}`;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '×';
      remove.title = '移除';
      remove.addEventListener('click', () => {
        lab.variants.splice(index, 1);
        renderVariants();
      });
      row.append(name, meta, remove);
      box.appendChild(row);
    });
  }

  function bodyFor(variant) {
    const iteration = {
      ...iterationInput(),
      v_mps: Number($id('labV')?.value || 0.4),
      load_model: variant.load,
      flow_area_model: variant.flow,
      force_model: variant.force,
      kernel: variant.kernel,
    };
    return {
      piston: pistonInput(),
      fluid: fluidInput(),
      coefficients: coefInput(),
      layers: layersInput(),
      iterate: iteration,
    };
  }

  async function runAll() {
    if (lab.running) return;
    if (!appState()?.baseUrl) {
      setStatus('后端尚未就绪', true);
      return;
    }
    if (!lab.variants.length) {
      setStatus('请先加入至少一个方案', true);
      return;
    }
    lab.running = true;
    const runBtn = $id('labRun');
    if (runBtn) runBtn.disabled = true;
    const tbody = $id('labTableBody');
    if (tbody) tbody.replaceChildren();
    const started = performance.now();
    try {
      for (let i = 0; i < lab.variants.length; i += 1) {
        const variant = lab.variants[i];
        setStatus(`运行 ${i + 1}/${lab.variants.length} · ${variant.label}`);
        const row = document.createElement('tr');
        const cells = [variant.label, comboLabel(variant)];
        for (let c = 0; c < 6; c += 1) cells.push('…');
        for (const text of cells) {
          const td = document.createElement('td');
          td.textContent = text;
          row.appendChild(td);
        }
        if (tbody) tbody.appendChild(row);
        try {
          const res = await fetch(`${appState().baseUrl}/api/iterate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(bodyFor(variant)),
          });
          const payload = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
          const meta = payload.meta || {};
          const values = [
            Number(meta.F_damper || 0).toFixed(1),
            Number(meta.dp_MPa || 0).toFixed(4),
            (Number(meta.A_flow_m2 || 0) * 1e6).toFixed(2),
            Number(meta.h_port_um || 0).toFixed(1),
            `${meta.iterations ?? '-'}${meta.converged ? '' : ' !'}`,
            `${Number(payload.elapsed_ms || 0).toFixed(0)} ms`,
          ];
          row.replaceChildren();
          for (const [idx, text] of [variant.label, comboLabel(variant), ...values].entries()) {
            const td = document.createElement('td');
            td.textContent = text;
            if (idx === 4 && !meta.converged) td.className = 'lab-bad';
            row.appendChild(td);
          }
          row.title = (meta.physics_model ? JSON.stringify(meta.physics_model) : '')
            + (payload.report?.warnings?.length ? `\n${payload.report.warnings.join('\n')}` : '');
        } catch (err) {
          row.className = 'lab-bad';
          row.title = err.message || String(err);
          row.lastElementChild.textContent = '失败';
        }
      }
      setStatus(`完成 ${lab.variants.length} 个方案 · ${((performance.now() - started) / 1000).toFixed(2)} s`);
    } finally {
      lab.running = false;
      if (runBtn) runBtn.disabled = false;
    }
  }

  function applyCurrent() {
    const sel = selection();
    const map = {
      itLoadModel: sel.load, itFlowModel: sel.flow,
      itForceModel: sel.force, itKernel: sel.kernel,
    };
    for (const [id, value] of Object.entries(map)) {
      const el = $id(id);
      if (el) el.value = value;
    }
    close();
    if (typeof scheduleRun === 'function') scheduleRun(0);
  }

  function setStatus(text, bad = false) {
    const el = $id('labStatus');
    if (!el) return;
    el.textContent = text;
    el.style.color = bad ? 'var(--warn)' : 'var(--muted)';
  }

  window.ModelLab = { open, close, addCurrent, runAll, applyCurrent };
})();
