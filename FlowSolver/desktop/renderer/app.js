'use strict';

/**
 * FlowSolver 桌面端渲染逻辑：单点求解（挠度场 → 压力场）与耦合迭代（Q→w→P→w′）。
 * 所有数值来自后端同一次求解，前端只做展示。
 */

const $ = (id) => document.getElementById(id);

const state = {
  baseUrl: null,
  appInfo: null,
  mode: 'single',
  layers: [
    { din: 18, dout: 42, t: 0.25 },
    { din: 18, dout: 36, t: 0.20 },
    { din: 18, dout: 30, t: 0.20 },
  ],
  last: null,
  ready: false,
  error: null,
  charts: {},
  hidden: { c1: new Set(), c2: new Set() },
  debounce: null,
  running: false,
  queued: false,
  autoRun: true,
  timer: null,
  started: 0,
  resultStale: false,
  design: {
    draft: null,
  },
  project: {
    path: null,
    createdAt: null,
    reserved: {},
    extra: {},
    schemes: { shim_stacks: [], restrictors: [] },
    active: { shim_stack: null, restrictor: null },
  },
  optimize: {
    target: [],
    tolerancePct: 10,
    direction: 'compression',
    catalog: null,
    search: { effort: 'balanced', seed: 20261201,
      max_evaluations: null, verify_top_k: null },
    screen: { n_radial: 12, n_theta: 12 },
    verify: { nl: true, n_radial: 16, n_theta: 12, window_load: false },
    acceleration: { fast_axisymmetric: true, cache: true, workers: 1 },
    result: null,
    selectedId: null,
    jobId: null,
    pollTimer: null,
    cancelRequested: false,
    dragIndex: null,
    editingChart: false,
    modelSignature: null,
  },
};

window.__shimtunerState = () => ({
  ready: state.ready,
  error: state.error,
  solver: state.mode,
  layerCount: state.layers.length,
  backend: state.baseUrl,
  headline: state.last ? state.last.headline : null,
  elapsedMs: state.last ? state.last.elapsed_ms : null,
  resultStale: state.resultStale,
  running: state.running,
  designDraft: state.design.draft ? {
    shapes: state.design.draft.sketch?.shapes?.length || 0,
    dirty: Boolean(state.design.draft.dirty),
  } : null,
  kpis: state.last && state.last.report
    ? state.last.report.kpis.map((k) => k.value) : [],
  optimizeJob: state.optimize.jobId,
  candidateCount: state.optimize.result?.candidates?.length || 0,
});

/* ------------------------------------------------------------------ */
/* 初始化                                                              */
/* ------------------------------------------------------------------ */
document.addEventListener('DOMContentLoaded', init);

async function init() {
  state.charts = {
    c1: new LineChart($('c1Canvas'), $('c1Tip')),
    c2: new LineChart($('c2Canvas'), $('c2Tip')),
  };
  wireUi();
  renderLayers();
  setMode('single', false);
  setBackendStatus({ status: 'starting', message: '正在连接数值后端…' });

  try {
    await resolveBackend();
    await loadConfig();
    applyDefaults();
    ensureSchemes();
    updateProjectBadge(null, '');
    refreshProjectList();
    setBackendStatus({ status: 'running', message: state.appInfo?.message || '数值后端就绪' });
    await runAnalysis(true);
  } catch (err) {
    state.error = err.message || String(err);
    showError(state.error);
    setBackendStatus({ status: 'error', message: state.error });
  }
}

async function resolveBackend() {
  const bridge = window.shimtuner;
  if (bridge) {
    state.appInfo = await bridge.getBackendInfo();
    if (state.appInfo.app?.version) {
      $('versionBadge').textContent = `v${state.appInfo.app.version}`;
    }
    bridge.onBackendStatus((payload) => {
      state.appInfo = { ...state.appInfo, ...payload };
      setBackendStatus(payload);
      if (payload.status === 'running' && payload.url) state.baseUrl = payload.url;
    });
    let info = state.appInfo;
    if (info.status !== 'running' || !info.url) info = await waitForBackendRunning(bridge);
    state.baseUrl = info.url;
    setBackendStatus(info);
    return;
  }
  const params = new URLSearchParams(location.search);
  state.baseUrl = (params.get('backend') || 'http://127.0.0.1:8761').replace(/\/$/, '');
  setBackendStatus({ status: 'running', message: `浏览器预览 · ${state.baseUrl}` });
}

function waitForBackendRunning(bridge) {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    const timer = setInterval(async () => {
      try {
        const info = await bridge.getBackendInfo();
        if (info.status === 'running' && info.url) {
          clearInterval(timer);
          resolve(info);
        } else if (Date.now() - started > 60000) {
          clearInterval(timer);
          reject(new Error(info.message || '后端启动超时'));
        }
      } catch (err) {
        clearInterval(timer);
        reject(err);
      }
    }, 400);
  });
}

async function loadConfig() {
  const res = await fetch(`${state.baseUrl}/api/config`);
  if (!res.ok) throw new Error(`配置读取失败 (${res.status})`);
  state.config = await res.json();
}

function applyPhysicsFields(obj) {
  if (!obj) return;
  if (obj.load_model) $('itLoadModel').value = obj.load_model;
  if (obj.flow_area_model) $('itFlowModel').value = obj.flow_area_model;
  if (obj.force_model) $('itForceModel').value = obj.force_model;
  if (obj.kernel && $('itKernel')) $('itKernel').value = obj.kernel;
  for (const [id, key] of [['itCompArea', 'compression_area_mm2'],
    ['itLoadR0', 'load_start_radius_mm'], ['itRebArea', 'rebound_area_mm2'],
    ['itOpenP', 'opening_pressure_MPa']]) {
    const val = obj[key];
    $(id).value = val === undefined || val === null ? '' : val;
  }
}

function applyDefaults() {
  const cfg = state.config?.preset || {};
  const p = cfg.piston || {};
  $('pD').value = p.d_piston_mm ?? 46;
  $('pRod').value = p.d_rod_mm ?? 18;
  $('pN').value = p.n_ports ?? 6;
  $('pW').value = p.port_width_mm ?? 8;
  $('pRad').value = p.port_radial_mm ?? 4;
  $('pR').value = p.port_radius_mm ?? 16;
  $('pSeat').value = p.clamp_diameter_mm ?? (2 * (p.seat_radius_mm ?? 9));
  $('pDeck').value = p.deck_height_mm ?? 0.10;
  $('pOuter').value = p.shim_outer_diameter_mm ?? (2 * (p.shim_outer_mm ?? 21));
  $('pBypD').value = p.bypass_d_mm ?? 0;
  $('pBypN').value = p.bypass_n ?? 0;

  const f = cfg.fluid || {};
  $('fRho').value = f.rho ?? 850;
  $('fCst').value = f.cSt ?? 15;
  $('fBack').value = f.p_back_MPa ?? 0;
  $('fVap').value = f.p_vapor_kPa ?? 0;
  $('fT').value = f.T_C ?? 40;
  $('fKv40').value = f.KV40 ?? 0;
  $('fKv100').value = f.KV100 ?? 0;
  $('fVI').value = f.VI ?? 0;

  const c = cfg.coefficients || {};
  $('cCd').value = c.C_d ?? 0.70;
  $('cCf').value = c.C_f ?? 0.30;
  $('cBypCd').value = p.bypass_Cd ?? 0.62;

  const g = cfg.gap || {};
  $('gLift').value = g.lift_mm ?? 0.15;
  $('gPower').value = g.power ?? 2.0;

  const o = cfg.operating || {};
  $('oVmax').value = o.v_max_mps ?? 0.5;
  $('oN').value = o.n_points ?? 21;
  $('oV').value = (o.v_max_mps ?? 0.5) * 0.5;

  const it = cfg.iterate || {};
  $('itV').value = it.v_mps ?? 0.15;
  $('itAlpha').value = it.alpha ?? 0.5;
  $('itTol').value = it.tol_um ?? 2.0;
  $('itMax').value = it.max_iter ?? 25;
  $('itNr').value = it.n_radial ?? 16;
  $('itNt').value = it.n_theta ?? 12;
  $('itNl').checked = Boolean(it.nl);
  $('secLoad').checked = Boolean(it.window_load || it.sector_load);
  $('itLoadModel').value = it.load_model || 'legacy_full_land';
  $('itFlowModel').value = it.flow_area_model || 'min_normal';
  $('itForceModel').value = it.force_model || 'pressure_drop_sum';
  if ($('itKernel')) $('itKernel').value = it.kernel || 'layered2d';
  $('itCompArea').value = it.compression_area_mm2 ?? '';
  $('itLoadR0').value = it.load_start_radius_mm ?? '';
  $('itRebArea').value = it.rebound_area_mm2 ?? '';

  const cv = cfg.curve || {};
  $('cvMin').value = cv.v_min_mps ?? 0.02;
  $('cvMax').value = cv.v_max_mps ?? 0.5;
  $('cvPts').value = cv.n_points ?? 6;
  document.querySelectorAll('input[name="rodValve"]').forEach((el) => {
    el.checked = el.value === 'mid';
  });
  $('rdMin').value = cv.v_min_mps ?? 0.02;
  $('rdMax').value = cv.v_max_mps ?? 0.5;
  $('rdPts').value = cv.n_points ?? 6;

  if (Array.isArray(cfg.layers) && cfg.layers.length) {
    state.layers = cfg.layers.map((l) => ({
      din: l.d_in_mm, dout: l.d_out_mm, t: l.t_mm,
    }));
    renderLayers();
  }
  initOptimizeDefaults(cfg.optimize || {});
}

/* ------------------------------------------------------------------ */
/* 交互                                                                */
/* ------------------------------------------------------------------ */
function wireUi() {
  document.querySelectorAll('.solver-btn[data-mode]').forEach((btn) => {
    btn.addEventListener('click', () => setMode(btn.dataset.mode));
  });
  $('addLayerBtn').addEventListener('click', () => {
    // 不添加预设阀片：沿用已填写的内径（取最后一片；空表则取第一片；再兜底 18）
    const last = state.layers[state.layers.length - 1] || {};
    const first = state.layers[0] || {};
    const din = Number(last.din ?? first.din);
    const dout = Number(last.dout ?? first.dout);
    state.layers.push({
      din: Number.isFinite(din) && din > 0 ? din : 18,
      dout: Number.isFinite(dout) && dout > 0 ? dout : 30,
      t: Number.isFinite(Number(last.t)) && Number(last.t) > 0
        ? Number(last.t) : 0.2,
    });
    renderLayers();
    scheduleRun();
  });
  document.querySelectorAll('input, select').forEach((el) => {
    el.addEventListener('input', () => {
      if (el.id === 'autoRun') {
        state.autoRun = el.checked;
        return;
      }
      if (el.closest?.('#designOverlay') || el.closest?.('#modelLabOverlay')) return;
      if (el.id === 'importFile') return;
      if (el.id && el.id.startsWith('proj')) return;
      if (el.closest?.('#optTargetRows')) return;
      if (el.id && el.id.startsWith('opt')) {
        if (state.optimize.result) {
          invalidateOptimizeResult();
          renderTargetEditor();
        }
        readOptimizeInputs();
        if (state.mode === 'optimize' && !state.optimize.result) {
          renderTargetEditor();
        }
        return;
      }
      invalidateOptimizeForModelChange();
      if (state.autoRun) scheduleRun();
    });
  });
  $('runBtn').addEventListener('click', () => runAnalysis(true));
  $('staleRunBtn')?.addEventListener('click', () => {
    hideError();
    runAnalysis(true);
  });
  $('restartBackendBtn').addEventListener('click', restartBackend);
  $('copyBtn').addEventListener('click', copyReport);
  $('importBtn').addEventListener('click', () => $('importFile').click());
  $('exportBtn').addEventListener('click', exportCase);
  $('importFile').addEventListener('change', importCaseFile);
  // 阀体设计模式：草图 → 标注 → 识别参数 → 写回输入框
  $('designBtn').addEventListener('click', () => {
    if (!window.ValveDesign) {
      hideError();
      showError(new Error('design.js 未加载（检查文件是否存在）'));
      return;
    }
    window.ValveDesign.open({
      piston: pistonInput(),
      layers: state.layers.map((l) => ({
        d_in_mm: Number(l.din), d_out_mm: Number(l.dout), t_mm: Number(l.t),
      })),
      draft: state.design.draft,
      onDraftChange: (draft) => {
        state.design.draft = clone(draft);
      },
      onApply: (params) => {
        const before = JSON.stringify(pistonInput());
        applyPistonParams(params);
        const changed = before !== JSON.stringify(pistonInput());
        if (changed) markResultsStale('阀体设计参数');
      },
    });
  });
  $('modelLabBtn')?.addEventListener('click', () => {
    if (!window.ModelLab) {
      hideError();
      showError(new Error('model-lab.js 未加载（检查文件是否存在）'));
      return;
    }
    window.ModelLab.open();
  });
  $('optAddPoint')?.addEventListener('click', addTargetPoint);
  $('optResetTarget')?.addEventListener('click', resetTargetFromCurrent);
  $('optImportCsv')?.addEventListener('click', () => $('optCsvFile').click());
  $('optCsvFile')?.addEventListener('change', importTargetCsv);
  $('optCancel')?.addEventListener('click', cancelOptimization);
  $('optParallel')?.addEventListener('change', updateParallelControls);
  $('optApply')?.addEventListener('click', applySelectedCandidate);
  $('optSaveScheme')?.addEventListener('click', saveSelectedCandidateScheme);
  wireTargetChart();
  wireProjectUi();
  $('errorClose').addEventListener('click', () => hideError());
  $('retryBtn').addEventListener('click', () => { hideError(); runAnalysis(true); });
  document.addEventListener('keydown', (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      if (!$('designOverlay')?.classList.contains('hidden')
          || !$('modelLabOverlay')?.classList.contains('hidden')) return;
      ev.preventDefault();
      runAnalysis(true);
    }
  });
}

function setMode(mode, doRun = true) {
  if (doRun && state.running && state.mode === 'optimize' &&
      mode === 'optimize') return;
  if (doRun && state.mode === 'optimize' && state.running &&
      mode !== 'optimize') {
    showError(new Error('逆优化任务运行中；请等待完成或先取消任务'));
    return;
  }
  if (mode === 'optimize') clearTimeout(state.debounce);
  state.mode = mode;
  document.querySelectorAll('.solver-btn[data-mode]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });
  const single = mode === 'single';
  const curve = mode === 'curve';
  const rod = mode === 'rod';
  const optimize = mode === 'optimize';
  $('gapPanel').classList.toggle('hidden', !single);
  $('opPanel').classList.toggle('hidden', !single);
  $('layerPanel').classList.toggle('hidden', single);
  $('iterPanel').classList.toggle('hidden', single || optimize);
  $('curvePanel').classList.toggle('hidden', !curve);
  $('rodPanel').classList.toggle('hidden', !rod);
  $('optimizePanel').classList.toggle('hidden', !optimize);
  $('standardReportGrid').classList.toggle('hidden', optimize);
  $('optimizeResultWrap').classList.toggle('hidden', !optimize);
  // 杆速模式下 Q(v) 为纯线性换算，不单独成图：F(v) 单图占满
  $('c2Card').classList.toggle('hidden', rod);
  $('chartsGrid').classList.toggle('single', rod);
  $('runBtn').querySelector('span:last-of-type').textContent =
    optimize ? '开始反推' : '运行';
  $('modeDesc').textContent = single
    ? '输入挠度场与活塞速度，求流道压力场与阻尼力。'
    : curve
      ? '沿速度序列逐点执行 Q→w→P→w′ 闭环迭代，输出 Q–F 曲线。'
      : rod
        ? 'Q 由杆速决定：Mid-valve Q=(A_p−A_rod)·v；Base-valve Q=A_rod·v（杆侵入体积）。'
        : optimize
          ? '目标 v–F → 离散片库搜索 → 完整目标重排 → vK/窗口载荷复核。'
          : '给定阀片堆叠与流量，迭代 Q→w→P→w′ 直到残差收敛。';
  if (doRun) {
    if (optimize) prepareOptimizeMode();
    else runAnalysis(true);
  }
}

/* ------------------------------------------------------------------ */
/* 请求                                                                */
/* ------------------------------------------------------------------ */
function num(id) { return Number($(id).value); }

function optNum(id) {
  const el = $(id);
  if (!el || el.value.trim() === '') return null;
  return Number(el.value);
}

function pistonInput() {
  return {
    d_piston_mm: num('pD'),
    d_rod_mm: num('pRod'),
    n_ports: Math.round(num('pN')),
    port_width_mm: num('pW'),
    port_radial_mm: num('pRad'),
    port_radius_mm: num('pR'),
    clamp_diameter_mm: num('pSeat'),
    deck_height_mm: num('pDeck'),
    shim_outer_diameter_mm: num('pOuter'),
    bypass_d_mm: num('pBypD'),
    bypass_n: Math.round(num('pBypN')),
    bypass_Cd: num('cBypCd'),
  };
}

/** 把「阀体设计」识别出的参数写回活塞/窗口输入框 */
function applyPistonParams(p) {
  const map = {
    pD: p.d_piston_mm, pRod: p.d_rod_mm, pN: p.n_ports,
    pW: p.port_width_mm, pRad: p.port_radial_mm, pR: p.port_radius_mm,
    pSeat: p.clamp_diameter_mm, pOuter: p.shim_outer_diameter_mm,
    pDeck: p.deck_height_mm,
  };
  for (const [id, val] of Object.entries(map)) {
    if (val !== undefined && val !== null && $(id)) $(id).value = val;
  }
  if (p.bypass_d_mm !== undefined && p.bypass_d_mm !== null && $('pBypD')) {
    $('pBypD').value = p.bypass_d_mm;
  }
  if (p.bypass_n !== undefined && p.bypass_n !== null && $('pBypN')) {
    $('pBypN').value = p.bypass_n;
  }
  invalidateOptimizeForModelChange();
}

function markResultsStale(source) {
  if (!state.last) return;
  state.resultStale = true;
  const notice = $('staleNotice');
  if (notice) {
    const label = notice.querySelector('span');
    if (label) {
      label.textContent = `${source || '输入参数'}已更新，当前结果仍对应旧输入。`;
    }
    notice.classList.remove('hidden');
  }
  if ($('elapsedBadge')) $('elapsedBadge').textContent = '待重新计算';
}

function clearResultStale() {
  state.resultStale = false;
  $('staleNotice')?.classList.add('hidden');
}

function normalizeDesignDraft(raw) {
  if (!raw || typeof raw !== 'object') return null;
  let draft;
  try {
    draft = clone(raw);
  } catch (err) {
    return null;
  }
  const shapes = draft.sketch?.shapes ?? draft.shapes;
  if (!Array.isArray(shapes)) return null;
  return {
    ...draft,
    version: Number(draft.version) || 1,
    sketch: {
      ...(draft.sketch || {}),
      shapes,
      nextId: Number(draft.sketch?.nextId) || Math.max(
        1, ...shapes.map((s) => Number(s.id) || 0)) + 1,
    },
    piston: draft.piston && typeof draft.piston === 'object'
      ? draft.piston : {},
    drawing: draft.drawing && typeof draft.drawing === 'object'
      ? draft.drawing : {},
    dirty: Boolean(draft.dirty),
  };
}

function fluidInput() {
  return {
    rho: num('fRho'), cSt: num('fCst'),
    p_back_MPa: num('fBack'), p_vapor_kPa: num('fVap'),
    T_C: num('fT'), KV40: num('fKv40'), KV100: num('fKv100'), VI: num('fVI'),
  };
}

function coefInput() { return { C_d: num('cCd'), C_f: num('cCf') }; }

function iterationInput() {
  return {
    alpha: num('itAlpha'),
    tol_um: num('itTol'),
    max_iter: Math.round(num('itMax')),
    relax_step_um: 150,
    nl: $('itNl').checked,
    n_radial: Math.round(num('itNr')),
    n_theta: Math.round(num('itNt')),
    window_load: $('secLoad').checked,
    load_model: $('itLoadModel').value,
    flow_area_model: $('itFlowModel').value,
    force_model: $('itForceModel').value,
    kernel: $('itKernel') ? $('itKernel').value : 'layered2d',
    compression_area_mm2: optNum('itCompArea'),
    load_start_radius_mm: optNum('itLoadR0'),
    rebound_area_mm2: optNum('itRebArea'),
    opening_pressure_MPa: optNum('itOpenP') ?? 0,
  };
}

function layersInput() {
  return state.layers.map((l) => ({
    d_in_mm: Number(l.din), d_out_mm: Number(l.dout), t_mm: Number(l.t),
  }));
}

function collect() {
  const base = {
    piston: pistonInput(), fluid: fluidInput(), coefficients: coefInput(),
  };
  if (state.mode === 'single') {
    return {
      ...base,
      gap: { mode: 'power_law', lift_mm: num('gLift'), power: num('gPower') },
      operating: {
        v_max_mps: num('oVmax'),
        n_points: Math.round(num('oN')),
        v_point_mps: num('oV'),
      },
      grid_points: 300,
    };
  }
  if (state.mode === 'curve') {
    return {
      ...base,
      layers: layersInput(),
      curve: {
        ...iterationInput(),
        v_min_mps: num('cvMin'),
        v_max_mps: num('cvMax'),
        n_points: Math.round(num('cvPts')),
      },
    };
  }
  if (state.mode === 'rod') {
    const layers = layersInput();
    const valveEl = document.querySelector('input[name="rodValve"]:checked');
    const body = {
      ...base,
      layers,
      valve_type: valveEl ? valveEl.value : 'mid',
      curve: {
        ...iterationInput(),
        v_min_mps: num('rdMin'),
        v_max_mps: num('rdMax'),
        n_points: Math.round(num('rdPts')),
      },
    };
    if ($('rdRebound').checked) body.layers_rebound = layers;
    return body;
  }
  if (state.mode === 'optimize') {
    readOptimizeInputs();
    return {
      ...base,
      layers: layersInput(),
      valve_type: rodValveValue(),
      target: {
        points: state.optimize.target.map((p) => ({
          v_mps: Number(p.v),
          F_N: Number(p.F),
          weight: Number(p.weight) > 0 ? Number(p.weight) : 1,
          tolerance_pct: p.tolerance == null || p.tolerance === ''
            ? null : Number(p.tolerance),
        })),
        tolerance_pct: state.optimize.tolerancePct,
        direction: state.optimize.direction,
      },
      catalog: optimizeCatalog(),
      search: {
        effort: state.optimize.search.effort,
        seed: state.optimize.search.seed,
        max_evaluations: state.optimize.search.max_evaluations,
        verify_top_k: state.optimize.search.verify_top_k,
      },
      acceleration: {
        fast_axisymmetric: Boolean(
          state.optimize.acceleration.fast_axisymmetric),
        cache: Boolean(state.optimize.acceleration.cache),
        workers: state.optimize.acceleration.workers,
      },
      screen: {
        alpha: num('itAlpha'),
        tol_um: num('itTol'),
        max_iter: Math.round(num('itMax')),
        nl: false,
        n_radial: state.optimize.screen.n_radial,
        n_theta: state.optimize.screen.n_theta,
        window_load: $('optWindowLoad').checked,
      },
      verify: {
        alpha: num('itAlpha'),
        tol_um: num('itTol'),
        max_iter: Math.round(num('itMax')),
        nl: $('optVerifyNl').checked,
        n_radial: state.optimize.verify.n_radial,
        n_theta: state.optimize.verify.n_theta,
        window_load: $('optWindowLoad').checked,
      },
    };
  }
  return {
    ...base,
    layers: layersInput(),
    iterate: { v_mps: num('itV'), ...iterationInput() },
  };
}

function scheduleRun(delay = 380) {
  if (state.mode === 'optimize') {
    invalidateOptimizeForModelChange();
    return;
  }
  if (!state.autoRun) return;
  clearTimeout(state.debounce);
  state.debounce = setTimeout(() => runAnalysis(false), delay);
}

async function runAnalysis(force) {
  if (!state.baseUrl) return;
  if (state.mode === 'optimize') {
    if (!force && !state.optimize.result) {
      prepareOptimizeMode();
      return;
    }
    if (state.optimize.target.length >= 3) await startOptimization();
    else prepareOptimizeMode();
    return;
  }
  if (state.running) { state.queued = true; return; }
  if (!force && !state.autoRun) return;
  state.running = true;
  state.queued = false;
  state.ready = false;
  state.started = Date.now();
  clearInterval(state.timer);
  state.timer = setInterval(() => {
    $('elapsedBadge').textContent = `计算中 ${((Date.now() - state.started) / 1000).toFixed(1)} s`;
  }, 200);
  $('runBtn').disabled = true;

  const path = state.mode === 'single' ? '/api/analyze'
    : state.mode === 'curve' ? '/api/fv-curve'
      : state.mode === 'rod' ? '/api/rod-curve' : '/api/iterate';
  const requestBody = collect();
  const requestSignature = JSON.stringify(requestBody);
  try {
    const res = await fetch(`${state.baseUrl}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(requestBody),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
    state.error = null;
    hideError();
    render(payload);
    state.ready = true;
    if (JSON.stringify(collect()) !== requestSignature) {
      markResultsStale('求解期间参数');
    }
  } catch (err) {
    state.error = err.message || String(err);
    showError(state.error);
  } finally {
    state.running = false;
    $('runBtn').disabled = false;
    clearInterval(state.timer);
    if (state.queued) { state.queued = false; runAnalysis(true); }
  }
}

/* ------------------------------------------------------------------ */
/* 渲染                                                                */
/* ------------------------------------------------------------------ */
function render(res) {
  state.last = res;
  clearResultStale();
  $('headline').textContent = res.headline;
  $('subline').textContent = `${res.solver_label} · 后端 ${state.baseUrl}`;
  $('elapsedBadge').textContent = `${res.elapsed_ms.toFixed(0)} ms`;
  $('reportBadge').textContent = res.solver_label;
  $('reportTime').textContent = new Date().toLocaleTimeString();
  renderKpis(res.report.kpis);
  renderWarnings(res.report.warnings);
  $('reportLines').textContent = (res.report.lines || []).join('\n');
  renderNotes(res.report.notes || []);

  let chartC1;
  let chartC2;
  let badge1;
  let badge2;
  if (state.mode === 'single') {
    chartC1 = res.charts.pressure; chartC2 = res.charts.force;
    badge1 = 'p(r)'; badge2 = 'F(v)';
  } else if (state.mode === 'curve') {
    chartC1 = res.charts.curve; chartC2 = res.charts.convergence;
    badge1 = 'F(Q)'; badge2 = '逐点收敛';
  } else if (state.mode === 'rod') {
    // Q(v) 是纯线性换算，不再单独画图；F(v) 单图占满高度
    chartC1 = res.charts.force;
    badge1 = 'F(v)';
  } else if (state.mode === 'optimize') {
    chartC1 = res.charts.fit;
    chartC2 = res.charts.error;
    badge1 = '目标 / 候选';
    badge2 = '误差 / 容差';
    state.optimize.result = res;
    $('c2Card').classList.remove('hidden');
    $('chartsGrid').classList.remove('single');
    $('standardReportGrid').classList.add('hidden');
    $('optimizeResultWrap').classList.remove('hidden');
    renderOptimizeCandidates();
  } else {
    chartC1 = res.charts.convergence; chartC2 = res.charts.deflection;
    badge1 = '残差'; badge2 = 'w(r)';
  }
  if (chartC1) renderChart('c1', chartC1, $('c1Title'));
  if (chartC2) renderChart('c2', chartC2, $('c2Title'));
  $('c1Badge').textContent = badge1;
  $('c2Badge').textContent = badge2 || '';
}

function renderKpis(kpis) {
  const wrap = $('kpis');
  wrap.innerHTML = '';
  for (const kpi of kpis) {
    const div = document.createElement('div');
    div.className = 'kpi';
    div.innerHTML = `<div class="k-label">${escapeHtml(kpi.label)}</div>` +
      `<div class="k-value">${escapeHtml(kpi.value)}</div>` +
      `<div class="k-hint">${escapeHtml(kpi.hint || '')}</div>`;
    wrap.appendChild(div);
  }
}

function renderWarnings(warnings) {
  const wrap = $('warnings');
  wrap.innerHTML = '';
  if (!warnings || warnings.length === 0) {
    wrap.classList.add('hidden');
    return;
  }
  wrap.classList.remove('hidden');
  for (const text of warnings) {
    const chip = document.createElement('span');
    chip.className = 'warn-chip';
    chip.textContent = text;
    wrap.appendChild(chip);
  }
}

function renderNotes(notes) {
  const ul = $('reportNotes');
  ul.innerHTML = '';
  for (const note of notes) {
    const li = document.createElement('li');
    li.textContent = note;
    ul.appendChild(li);
  }
}

function renderChart(key, chartData, titleEl) {
  if (!chartData) return;
  titleEl.textContent = chartData.title;
  const chart = state.charts[key];
  chart.setData(chartData);
  const legend = $(`${key}Legend`);
  legend.innerHTML = '';
  const hidden = state.hidden[key];
  const valid = new Set(chartData.series.map((s) => s.id));
  for (const id of [...hidden]) if (!valid.has(id)) hidden.delete(id);
  for (const series of chartData.series) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'legend-item' + (hidden.has(series.id) ? ' off' : '');
    const dash = ['dash', 'dot', 'dashdot'].includes(series.dash) ? 'dashed' : 'solid';
    btn.innerHTML =
      `<span class="legend-swatch" style="color:${series.color};` +
      `border-top-style:${dash}"></span><span>${escapeHtml(series.label)}</span>`;
    btn.addEventListener('click', () => {
      if (hidden.has(series.id)) hidden.delete(series.id);
      else hidden.add(series.id);
      btn.classList.toggle('off', hidden.has(series.id));
      chart.setHidden(new Set(hidden));
    });
    legend.appendChild(btn);
  }
  chart.setHidden(new Set(hidden));
}

/* ------------------------------------------------------------------ */
/* 阀片堆叠                                                            */
/* ------------------------------------------------------------------ */
function renderLayers() {
  const wrap = $('layerRows');
  wrap.innerHTML = '';
  state.layers.forEach((layer, index) => {
    const row = document.createElement('div');
    row.className = 'layer-row';
    row.innerHTML =
      `<span class="idx">${index + 1}</span>` +
      `<input type="number" step="1" min="1" value="${layer.din}">` +
      `<input type="number" step="1" min="1" value="${layer.dout}">` +
      `<input type="number" step="1" min="0" value="${layer.t}">` +
      `<button class="btn tiny ghost" type="button" title="删除">✕</button>`;
    const [din, dout, t] = row.querySelectorAll('input');
    const sync = () => {
      layer.din = Number(din.value);
      layer.dout = Number(dout.value);
      layer.t = Number(t.value);
      $('layerSummary').textContent =
        `${state.layers.length} 片 · 总厚 ${state.layers.reduce((a, l) => a + Number(l.t), 0).toFixed(2)} mm`;
      scheduleRun();
    };
    din.addEventListener('input', sync);
    dout.addEventListener('input', sync);
    t.addEventListener('input', sync);
    row.querySelector('button').addEventListener('click', () => {
      if (state.layers.length <= 1) return;
      state.layers.splice(index, 1);
      renderLayers();
      scheduleRun();
    });
    wrap.appendChild(row);
  });
  $('layerSummary').textContent =
    `${state.layers.length} 片 · 总厚 ${state.layers.reduce((a, l) => a + Number(l.t), 0).toFixed(2)} mm`;
}

/* ------------------------------------------------------------------ */
/* 目标 v–F 反推                                                       */
/* ------------------------------------------------------------------ */
function initOptimizeDefaults(cfg = {}) {
  const catalog = cfg.catalog || {};
  const incomingOd = Array.isArray(catalog.d_out_mm) && catalog.d_out_mm.length
    ? catalog.d_out_mm : null;
  $('optDirection').value = cfg.target?.direction || 'compression';
  $('optTol').value = cfg.target?.tolerance_pct ?? 10;
  $('optEffort').value = cfg.search?.effort || 'balanced';
  $('optSeed').value = cfg.search?.seed ?? 20261201;
  $('optMaxEval').value = cfg.search?.max_evaluations ?? '';
  $('optVerifyK').value = cfg.search?.verify_top_k ?? '';
  $('optOdList').value = (incomingOd || defaultOuterCatalog()).join(',');
  $('optTList').value = (catalog.t_mm?.length
    ? catalog.t_mm : [0.10, 0.15, 0.20, 0.25, 0.30]).join(',');
  $('optMinLayers').value = catalog.min_layers ?? 1;
  $('optMaxLayers').value = Math.max(
    state.layers.length, catalog.max_layers ?? 5);
  $('optMaxTotal').value = catalog.max_total_t_mm ?? 2.0;
  $('optScreenNr').value = cfg.screen?.n_radial ?? 12;
  $('optScreenNt').value = cfg.screen?.n_theta ?? 12;
  $('optVerifyNr').value = cfg.verify?.n_radial ?? 16;
  $('optVerifyNt').value = cfg.verify?.n_theta ?? 12;
  $('optVerifyNl').checked = cfg.verify?.nl !== false;
  $('optWindowLoad').checked = Boolean(cfg.verify?.window_load);
  const acceleration = cfg.acceleration || {};
  $('optFastAxisym').checked = acceleration.fast_axisymmetric !== false;
  $('optCacheMode').checked = acceleration.cache !== false;
  const workers = acceleration.workers ?? 1;
  $('optParallel').checked = workers !== 1 && workers !== '1';
  $('optWorkers').value = $('optParallel').checked ? String(workers) : 'auto';
  updateParallelControls();
  state.optimize.tolerancePct = Number($('optTol').value) || 10;
  state.optimize.direction = $('optDirection').value;
  readOptimizeInputs();
  renderTargetRows();
}

function defaultOuterCatalog() {
  const outer = Number($('pOuter')?.value) || 42;
  const seat = Number($('pSeat')?.value) || 18;
  const values = new Set(state.layers.map((l) => Number(l.dout)).filter(
    (v) => Number.isFinite(v) && v > seat && v <= outer));
  const first = Math.max(seat + 6, Math.ceil((seat + 2) / 2) * 2);
  for (let d = first; d <= outer + 1e-9; d += 2) values.add(Number(d.toFixed(3)));
  return [...values].sort((a, b) => a - b);
}

function parseNumberList(text) {
  return String(text || '').split(/[,，;\s]+/)
    .map((v) => Number(v.trim()))
    .filter((v) => Number.isFinite(v) && v > 0);
}

function optimizeCatalog() {
  const seat = Number($('pSeat').value);
  const outerLimit = Number($('pOuter').value);
  const ods = new Set(parseNumberList($('optOdList').value)
    .filter((d) => d > seat && d <= outerLimit + 1e-9));
  const thicknesses = new Set(parseNumberList($('optTList').value));
  for (const layer of state.layers) {
    if (Number(layer.dout) > seat && Number(layer.dout) <= outerLimit) {
      ods.add(Number(layer.dout));
    }
    if (Number(layer.t) > 0) thicknesses.add(Number(layer.t));
  }
  const requestedMin = Math.max(
    1, Math.round(Number($('optMinLayers').value) || 1));
  const requestedMax = Math.max(
    1, Math.round(Number($('optMaxLayers').value) || 5));
  return {
    d_in_mm: seat,
    d_out_mm: [...ods].sort((a, b) => a - b),
    t_mm: [...thicknesses].sort((a, b) => a - b),
    min_layers: Math.min(12, requestedMin),
    max_layers: Math.min(12, requestedMax),
    max_total_t_mm: Number($('optMaxTotal').value) || 2.0,
  };
}

function readOptimizeInputs() {
  state.optimize.tolerancePct = Math.max(
    0.1, Number($('optTol').value) || 10);
  state.optimize.direction = $('optDirection').value === 'rebound'
    ? 'rebound' : 'compression';
  const maxEval = Number($('optMaxEval').value);
  const verifyK = Number($('optVerifyK').value);
  state.optimize.search = {
    effort: $('optEffort').value,
    seed: Math.max(0, Math.round(Number($('optSeed').value) || 0)),
    max_evaluations: Number.isFinite(maxEval) && maxEval >= 20
      ? Math.round(maxEval) : null,
    verify_top_k: Number.isFinite(verifyK) && verifyK >= 1
      ? Math.round(verifyK) : null,
  };
  state.optimize.catalog = optimizeCatalog();
  state.optimize.screen = {
    n_radial: Math.round(Number($('optScreenNr').value) || 12),
    n_theta: Math.round(Number($('optScreenNt').value) || 12),
  };
  state.optimize.verify = {
    nl: $('optVerifyNl').checked,
    n_radial: Math.round(Number($('optVerifyNr').value) || 16),
    n_theta: Math.round(Number($('optVerifyNt').value) || 12),
    window_load: $('optWindowLoad').checked,
  };
  const parallel = $('optParallel').checked;
  const workerValue = $('optWorkers').value || 'auto';
  state.optimize.acceleration = {
    fast_axisymmetric: $('optFastAxisym').checked,
    cache: $('optCacheMode').checked,
    workers: parallel
      ? (workerValue === 'auto' ? 'auto' : Number(workerValue))
      : 1,
  };
}

function updateParallelControls() {
  const enabled = Boolean($('optParallel')?.checked);
  if ($('optWorkers')) $('optWorkers').disabled = !enabled;
}

function optimizeModelSignature() {
  return JSON.stringify({
    piston: pistonInput(),
    fluid: fluidInput(),
    coefficients: coefInput(),
    layers: layersInput(),
    valve_type: rodValveValue(),
  });
}

function invalidateOptimizeForModelChange() {
  if (state.mode !== 'optimize' || !state.optimize.result) return;
  if (state.optimize.modelSignature
      && optimizeModelSignature() === state.optimize.modelSignature) return;
  invalidateOptimizeResult();
  state.last = null;
  renderTargetEditor();
}

function sortedTargetPoints() {
  return state.optimize.target
    .filter((p) => Number.isFinite(Number(p.v)) && Number(p.v) > 0)
    .slice()
    .sort((a, b) => Number(a.v) - Number(b.v));
}

function renderTargetRows() {
  const wrap = $('optTargetRows');
  wrap.innerHTML = '';
  sortedTargetPoints().forEach((point, index) => {
    const row = document.createElement('div');
    row.className = 'target-point-row';
    row.innerHTML =
      `<span class="idx">${index + 1}</span>` +
      `<input type="number" min="0.001" step="0.01" value="${Number(point.v)}" title="速度 m/s">` +
      `<input type="number" min="0" step="1" value="${Number(point.F)}" title="目标力 N">` +
      `<input type="number" min="0.001" step="0.5" value="${point.weight ?? 1}" title="权重">` +
      `<input type="number" min="0.1" max="100" step="1" value="${point.tolerance ?? ''}" placeholder="%">` +
      `<button type="button" title="删除目标点">✕</button>`;
    const [v, force, weight, tolerance] = row.querySelectorAll('input');
    const sync = () => {
      invalidateOptimizeResult();
      point.v = Number(v.value);
      point.F = Number(force.value);
      point.weight = Number(weight.value) || 1;
      point.tolerance = tolerance.value === '' ? null : Number(tolerance.value);
      if (!$('optTol').value) $('optTol').value = 10;
      if (state.mode === 'optimize' && !state.optimize.result) {
        state.optimize.target = sortedTargetPoints();
        renderTargetEditor();
      }
    };
    [v, force, weight, tolerance].forEach((el) => el.addEventListener('change', sync));
    row.querySelector('button').addEventListener('click', () => {
      invalidateOptimizeResult();
      state.optimize.target = state.optimize.target.filter((p) => p !== point);
      renderTargetRows();
      renderTargetEditor();
    });
    wrap.appendChild(row);
  });
  if (!state.optimize.target.length) {
    const empty = document.createElement('div');
    empty.className = 'fem-hint';
    empty.textContent = '尚无目标点。点击“当前曲线”生成，或导入 CSV。';
    wrap.appendChild(empty);
  }
}

function invalidateOptimizeResult() {
  state.optimize.result = null;
  state.optimize.selectedId = null;
  $('optApply').disabled = true;
  $('optSaveScheme').disabled = true;
}

function targetChartData() {
  const points = sortedTargetPoints();
  const tolerance = Math.max(0.1, Number($('optTol').value) || 10) / 100;
  const xs = points.map((p) => Number(p.v));
  const ys = points.map((p) => Number(p.F));
  return {
    title: '编辑目标 v–F（拖动圆点，双击空白添加）',
    x_label: '杆速 v [m/s]',
    y_label: '阻尼力 F [N]',
    series: [
      { id: 'target', label: '目标曲线', color: '#fbbf24',
        dash: 'dash', width: 2.2, marker: 'circle', x: xs, y: ys },
      { id: 'upper', label: `+${Number((tolerance * 100).toFixed(1))}% 容差`,
        color: '#34d399',
        dash: 'dot', width: 1.1, marker: 'none',
        x: xs, y: ys.map((f) => f * (1 + tolerance)) },
      { id: 'lower', label: `−${Number((tolerance * 100).toFixed(1))}% 容差`,
        color: '#34d399',
        dash: 'dot', width: 1.1, marker: 'none',
        x: xs, y: ys.map((f) => Math.max(0, f * (1 - tolerance))) },
    ],
    markers: [],
  };
}

function renderTargetEditor() {
  if (state.mode !== 'optimize' || state.optimize.result) return;
  state.optimize.editingChart = true;
  renderWarnings([]);
  $('headline').textContent = state.optimize.target.length >= 3
    ? '编辑目标 v–F 曲线'
    : '目标曲线至少需要 3 个点';
  $('subline').textContent =
    '目标反推 · 拖动圆点/表格编辑，完成后点击“开始反推”';
  $('reportBadge').textContent = '目标准备';
  $('elapsedBadge').textContent = '—';
  $('c2Card').classList.add('hidden');
  $('chartsGrid').classList.add('single');
  $('optimizeResultWrap').classList.remove('hidden');
  $('standardReportGrid').classList.add('hidden');
  renderChart('c1', targetChartData(), $('c1Title'));
  $('c1Badge').textContent = '可编辑目标';
  renderOptimizeCandidates();
}

function chartPointData(event) {
  const chart = state.charts.c1;
  const geom = chart?.geom;
  if (!geom) return null;
  const rect = chart.canvas.getBoundingClientRect();
  const mx = event.clientX - rect.left;
  const my = event.clientY - rect.top;
  const { PAD, plotW, plotH, xmin, xmax, ymin, ymax } = geom;
  if (mx < PAD.l || mx > PAD.l + plotW || my < PAD.t || my > PAD.t + plotH) {
    return null;
  }
  return {
    v: xmin + ((mx - PAD.l) / plotW) * (xmax - xmin),
    F: ymin + ((PAD.t + plotH - my) / plotH) * (ymax - ymin),
    mx, my,
  };
}

function nearestTargetIndex(data) {
  const chart = state.charts.c1;
  if (!chart?.geom) return -1;
  const geom = chart.geom;
  let best = -1;
  let distance = Infinity;
  state.optimize.target.forEach((point, index) => {
    const px = geom.px(Number(point.v));
    const py = geom.py(Number(point.F));
    const d = Math.hypot(px - data.mx, py - data.my);
    if (d < 16 && d < distance) {
      best = index;
      distance = d;
    }
  });
  return best;
}

function wireTargetChart() {
  const canvas = $('c1Canvas');
  canvas.addEventListener('mousedown', (event) => {
    if (state.mode !== 'optimize' || state.optimize.result ||
        !state.optimize.editingChart) return;
    const data = chartPointData(event);
    if (!data) return;
    const index = nearestTargetIndex(data);
    if (index < 0) return;
    state.optimize.dragIndex = index;
    event.preventDefault();
  });
  canvas.addEventListener('mousemove', (event) => {
    if (state.optimize.dragIndex == null ||
        state.mode !== 'optimize' || state.optimize.result) return;
    const data = chartPointData(event);
    if (!data) return;
    const point = state.optimize.target[state.optimize.dragIndex];
    if (!point) return;
    invalidateOptimizeResult();
    point.v = Math.max(0.001, data.v);
    point.F = Math.max(0, data.F);
    renderTargetEditor();
  });
  const finish = () => {
    if (state.optimize.dragIndex == null) return;
    state.optimize.dragIndex = null;
    state.optimize.target = sortedTargetPoints();
    renderTargetRows();
    renderTargetEditor();
  };
  canvas.addEventListener('mouseup', finish);
  canvas.addEventListener('mouseleave', finish);
  canvas.addEventListener('dblclick', (event) => {
    if (state.mode !== 'optimize' || state.optimize.result) return;
    const data = chartPointData(event);
    if (!data) return;
    const index = nearestTargetIndex(data);
    if (index >= 0) {
      invalidateOptimizeResult();
      state.optimize.target.splice(index, 1);
    } else {
      invalidateOptimizeResult();
      state.optimize.target.push({
        v: Math.max(0.001, data.v),
        F: Math.max(0, data.F),
        weight: 1,
        tolerance: null,
      });
      state.optimize.target = sortedTargetPoints();
    }
    renderTargetRows();
    renderTargetEditor();
  });
  canvas.addEventListener('contextmenu', (event) => {
    if (state.mode !== 'optimize' || state.optimize.result) return;
    const data = chartPointData(event);
    if (!data) return;
    const index = nearestTargetIndex(data);
    if (index >= 0) {
      event.preventDefault();
      invalidateOptimizeResult();
      state.optimize.target.splice(index, 1);
      renderTargetRows();
      renderTargetEditor();
    }
  });
}

function addTargetPoint() {
  invalidateOptimizeResult();
  const points = sortedTargetPoints();
  const maxV = points.length ? Number(points[points.length - 1].v) : 0.25;
  const maxF = points.length ? Number(points[points.length - 1].F) : 200;
  state.optimize.target.push({
    v: Math.max(0.01, maxV + Math.max(0.02, maxV * 0.25)),
    F: Math.max(0, maxF * 1.2),
    weight: 1,
    tolerance: null,
  });
  state.optimize.target = sortedTargetPoints();
  renderTargetRows();
  renderTargetEditor();
}

async function resetTargetFromCurrent() {
  if (!state.baseUrl) return;
  if (state.running) return;
  readOptimizeInputs();
  state.ready = false;
  const direction = $('optDirection').value;
  const body = {
    layers: layersInput(),
    piston: pistonInput(),
    fluid: fluidInput(),
    coefficients: coefInput(),
    valve_type: rodValveValue(),
    curve: {
      ...iterationInput(),
      nl: state.optimize.verify.nl,
      n_radial: state.optimize.verify.n_radial,
      n_theta: state.optimize.verify.n_theta,
      window_load: state.optimize.verify.window_load,
      v_min_mps: Number($('rdMin').value) || 0.05,
      v_max_mps: Number($('rdMax').value) || 0.25,
      n_points: Math.max(3, Math.round(Number($('rdPts').value) || 6)),
    },
  };
  if (direction === 'rebound') body.layers_rebound = layersInput();
  const run = $('runBtn');
  run.disabled = true;
  const label = run.querySelector('span:last-of-type');
  const previous = label.textContent;
  label.textContent = '生成当前曲线…';
  try {
    const res = await fetch(`${state.baseUrl}/api/rod-curve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
    const branch = payload.meta.branches[direction]
      || payload.meta.branches.compression
      || Object.values(payload.meta.branches)[0];
    state.optimize.target = branch.points.map((p) => ({
      v: Number(p.v_mps),
      F: Number(p.F_N),
      weight: 1,
      tolerance: null,
    }));
    state.optimize.result = null;
    state.optimize.selectedId = null;
    state.optimize.direction = direction;
    renderTargetRows();
    renderTargetEditor();
    hideError();
  } catch (err) {
    showError(err);
  } finally {
    run.disabled = false;
    label.textContent = previous;
    state.ready = true;
  }
}

function parseTargetCsv(text) {
  const rows = [];
  const lines = String(text || '').replace(/^\uFEFF/, '').split(/\r?\n/);
  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const cells = line.split(/[,;\t]+/).map((x) => x.trim());
    const v = Number(cells[0]);
    const force = Number(cells[1]);
    if (!Number.isFinite(v) || !Number.isFinite(force)) continue;
    const weight = Number(cells[2]);
    const tolerance = Number(cells[3]);
    rows.push({
      v,
      F: force,
      weight: Number.isFinite(weight) && weight > 0 ? weight : 1,
      tolerance: Number.isFinite(tolerance) && tolerance > 0
        ? tolerance : null,
    });
  }
  return rows;
}

function importTargetCsv(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const points = parseTargetCsv(reader.result);
      if (points.length < 3) throw new Error('目标 CSV 至少需要 3 个有效 v,F 行');
      const sorted = points.sort((a, b) => a.v - b.v);
      for (let i = 1; i < sorted.length; i += 1) {
        if (Math.abs(sorted[i].v - sorted[i - 1].v) < 1e-12) {
          throw new Error(`目标 CSV 速度重复: ${sorted[i].v}`);
        }
      }
      if (sorted.some((p) => p.v <= 0 || p.F < 0)) {
        throw new Error('目标 CSV 要求 v>0 且 F≥0');
      }
      state.optimize.target = sorted;
      state.optimize.result = null;
      state.optimize.selectedId = null;
      renderTargetRows();
      renderTargetEditor();
      hideError();
    } catch (err) {
      showError(err);
    }
  };
  reader.readAsText(file, 'utf-8');
  event.target.value = '';
}

function prepareOptimizeMode() {
  state.ready = false;
  readOptimizeInputs();
  if (state.optimize.result) {
    render(state.optimize.result);
    state.ready = true;
    return;
  }
  if (!state.optimize.target.length) {
    resetTargetFromCurrent();
    return;
  }
  renderTargetRows();
  renderTargetEditor();
  state.ready = true;
}

function setOptimizeRunning(running) {
  state.running = running;
  document.querySelectorAll('.sidebar input, .sidebar select, .sidebar button')
    .forEach((el) => {
      if (running) {
        if (el.id === 'optCancel') return;
        el.dataset.optimizeWasDisabled = el.disabled ? '1' : '0';
        el.disabled = true;
      } else if (el.dataset.optimizeWasDisabled !== undefined) {
        el.disabled = el.dataset.optimizeWasDisabled === '1';
        delete el.dataset.optimizeWasDisabled;
      }
    });
  $('runBtn').disabled = running;
  $('optCancel').classList.toggle('hidden', !running);
  $('optProgressWrap').classList.toggle('hidden', !running);
  if (!running) clearInterval(state.timer);
}

function renderOptimizeProgress(payload) {
  const pct = Math.round(Math.max(0, Math.min(1, Number(payload.progress) || 0)) * 100);
  $('optProgressWrap').classList.remove('hidden');
  $('optProgressText').textContent =
    payload.message || payload.stage || '优化中…';
  $('optProgressPct').textContent = `${pct}%`;
  $('optProgressBar').style.width = `${pct}%`;
  const best = payload.best_summary;
  $('optProgressBest').textContent = best
    ? `当前 #${best.n_layers || (best.layers || []).length} 片 · ` +
      `RMSE ${(Number(best.rmse_normalized || 0) * 100).toFixed(1)}% · ` +
      `带外 ${best.out_of_band_count ?? '—'}`
    : '';
  $('elapsedBadge').textContent =
    `${payload.stage || '优化中'} · ${pct}%`;
}

async function startOptimization() {
  if (!state.baseUrl || state.running) return;
  readOptimizeInputs();
  state.optimize.target = sortedTargetPoints();
  if (state.optimize.target.length < 3) {
    showError(new Error('目标曲线至少需要 3 个点'));
    return;
  }
  state.optimize.result = null;
  state.optimize.selectedId = null;
  state.optimize.cancelRequested = false;
  state.ready = false;
  renderOptimizeCandidates();
  setOptimizeRunning(true);
  renderOptimizeProgress({ progress: 0, message: '正在创建逆优化任务…' });
  $('runBtn').querySelector('span:last-of-type').textContent = '优化中…';
  try {
    const res = await fetch(`${state.baseUrl}/api/optimize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(collect()),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
    state.optimize.jobId = payload.job_id;
    state.optimize.modelSignature = optimizeModelSignature();
    hideError();
    pollOptimization(payload.job_id);
  } catch (err) {
    setOptimizeRunning(false);
    $('runBtn').querySelector('span:last-of-type').textContent = '开始反推';
    showError(err);
  }
}

async function pollOptimization(jobId) {
  clearTimeout(state.optimize.pollTimer);
  try {
    const res = await fetch(`${state.baseUrl}/api/optimize/${jobId}`);
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
    if (state.optimize.jobId !== jobId) return;
    renderOptimizeProgress(payload);
    if (payload.status === 'done') {
      state.optimize.jobId = null;
      setOptimizeRunning(false);
      state.ready = true;
      $('runBtn').querySelector('span:last-of-type').textContent = '再次反推';
      state.optimize.result = payload.result || null;
      state.optimize.selectedId = payload.result?.best?.id || null;
      if (payload.result) render(payload.result);
      $('optProgressText').textContent = '优化完成';
      return;
    }
    if (payload.status === 'failed') {
      state.optimize.jobId = null;
      setOptimizeRunning(false);
      $('runBtn').querySelector('span:last-of-type').textContent = '重新反推';
      throw new Error(payload.error || payload.message || '优化失败');
    }
    if (payload.status === 'cancelled') {
      state.optimize.jobId = null;
      setOptimizeRunning(false);
      $('runBtn').querySelector('span:last-of-type').textContent = '开始反推';
      $('optProgressText').textContent = '任务已取消（未生成候选结果）';
      state.ready = true;
      hideError();
      return;
    }
    state.optimize.pollTimer = setTimeout(
      () => pollOptimization(jobId), 500);
  } catch (err) {
    state.optimize.jobId = null;
    setOptimizeRunning(false);
    showError(err);
  }
}

async function cancelOptimization() {
  const id = state.optimize.jobId;
  if (!id) return;
  state.optimize.cancelRequested = true;
  $('optCancel').disabled = true;
  try {
    const res = await fetch(`${state.baseUrl}/api/optimize/${id}/cancel`, {
      method: 'POST',
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
    renderOptimizeProgress(payload);
  } catch (err) {
    showError(err);
  } finally {
    $('optCancel').disabled = false;
  }
}

function selectedOptimizeCandidate() {
  const result = state.optimize.result;
  if (!result) return null;
  return (result.candidates || []).find(
    (c) => c.id === state.optimize.selectedId) || result.best || null;
}

function renderExecutionMeta(meta) {
  const target = $('optExecutionMeta');
  if (!target) return;
  const execution = meta?.execution || meta?.performance || {};
  if (!execution || Object.keys(execution).length === 0) {
    const parallel = $('optParallel').checked;
    const workers = parallel ? $('optWorkers').value : '1';
    const kernel = $('optFastAxisym').checked ? '轴对称快路径' : '仅 2D';
    const cache = $('optCacheMode').checked ? '缓存开启' : '缓存关闭';
    target.textContent =
      `执行策略：${kernel} + 2D 终验 · workers=${workers} · ${cache}`;
    target.classList.remove('warn');
    return;
  }
  const parts = [];
  const kernelPaths = Array.isArray(execution.kernel_paths)
    ? execution.kernel_paths : [];
  const kernel = execution.kernel_path || execution.kernel
    || (kernelPaths.length ? kernelPaths.join(' → ') : null)
    || meta?.kernel_path || '自动';
  const workers = execution.workers ?? (
    $('optParallel').checked ? $('optWorkers').value : 1);
  parts.push(`执行策略：${kernel} · workers=${workers}`);
  if (execution.cache_enabled === false) parts.push('缓存：关闭');
  const cache = execution.cache || {};
  const hits = cache.hits ?? execution.cache_hits;
  const misses = cache.misses ?? execution.cache_misses;
  if (hits !== undefined || misses !== undefined) {
    parts.push(`缓存：命中 ${hits ?? 0} / 未命中 ${misses ?? 0}`);
  }
  const timings = execution.timings_ms || execution.stage_ms || {};
  const timingText = Object.entries(timings)
    .filter(([, value]) => Number.isFinite(Number(value)))
    .map(([key, value]) => `${key} ${(Number(value) / 1000).toFixed(2)}s`);
  if (timingText.length) parts.push(`阶段：${timingText.join(' · ')}`);
  const calibration = execution.axisym_calibration || {};
  if (Number.isFinite(Number(calibration.force_factor))) {
    parts.push(
      `快路径标定：×${Number(calibration.force_factor).toFixed(3)} → ` +
      `${calibration.reference || '2D 参考'}`);
  }
  const delta = execution.reference_max_force_delta_pct
    ?? execution.max_reference_delta_pct;
  if (delta !== undefined && Number.isFinite(Number(delta))) {
    parts.push(`快路径最大力偏差：${Number(delta).toFixed(3)}%`);
  }
  const fallbacks = [
    ...(execution.fallbacks || execution.fast_path_fallbacks || []),
  ];
  if (execution.fallback_reason) fallbacks.push(execution.fallback_reason);
  if (fallbacks.length) {
    const reasons = fallbacks.map((x) =>
      typeof x === 'string' ? x : (x.reason || x.message || JSON.stringify(x)));
    parts.push(`2D 回退：${reasons.slice(0, 3).join('；')}`);
  }
  const warnings = execution.warnings || [];
  if (warnings.length) parts.push(`告警：${warnings.slice(0, 3).join('；')}`);
  target.textContent = parts.join('\n');
  target.classList.toggle(
    'warn', fallbacks.length > 0 || warnings.length > 0);
}

function renderOptimizeCandidates() {
  const wrap = $('optCandidateRows');
  if (!wrap) return;
  const result = state.optimize.result;
  wrap.innerHTML = '';
  if (!result) {
    renderExecutionMeta(null);
    $('optCandidateDetail').textContent =
      '目标点 ≥3 后点击“开始反推”。默认使用线性筛选、完整目标重排与高保真复核。';
    $('optApply').disabled = true;
    $('optSaveScheme').disabled = true;
    return;
  }
  renderExecutionMeta(result.meta);
  const selected = selectedOptimizeCandidate();
  for (const candidate of result.candidates || []) {
    const row = document.createElement('tr');
    row.classList.toggle('selected', candidate.id === selected?.id);
    const labels = candidate.pareto_labels || [];
    row.innerHTML =
      `<td><div class="candidate-name">${escapeHtml(candidate.id)}` +
      labels.slice(0, 2).map((x) => `<span class="pareto-chip">${escapeHtml(x)}</span>`).join('') +
      `</div></td>` +
      `<td class="cell-geo">${escapeHtml((candidate.layers || []).map(
        (l) => `Ø${l.d_out_mm}×${l.t_mm}`).join(' / '))}</td>` +
      `<td class="cell-h">${(Number(candidate.metrics?.rmse_normalized || 0) * 100).toFixed(2)}%</td>` +
      `<td>${candidate.metrics?.out_of_band_count ?? '—'}</td>` +
      `<td>${Number(candidate.engineering_cost || 0).toFixed(2)}</td>`;
    row.addEventListener('click', () => {
      state.optimize.selectedId = candidate.id;
      renderOptimizeCandidates();
      renderSelectedCandidateCharts();
    });
    wrap.appendChild(row);
  }
  if (!selected) return;
  const rows = selected.metrics?.points || [];
  const detail = [
    `候选 ${selected.id} · ${selected.fidelity === 'verify' ? '高保真复核' : '筛选/最佳努力'}`,
    `层数 ${selected.n_layers} · 总厚 ${Number(selected.total_t_mm).toFixed(2)} mm`,
    ...rows.map((p) =>
      `v=${Number(p.v_mps).toFixed(3)}  F=${Number(p.predicted_F_N).toFixed(1)}` +
      ` / ${Number(p.target_F_N).toFixed(1)} N  误差 ${Number(p.relative_error_pct).toFixed(1)}%` +
      `  ${p.within_band ? '✓' : '×'}`),
    '',
    '堆叠（第 1 片贴活塞）:',
    ...selected.layers.map((l, i) =>
      `${i + 1}. Ø${l.d_out_mm} × Ø${l.d_in_mm} × ${l.t_mm} mm`),
  ].join('\n');
  $('optCandidateDetail').textContent = detail;
  $('optApply').disabled = false;
  $('optSaveScheme').disabled = false;
}

function candidateChartData(candidate) {
  const rows = candidate?.metrics?.points || [];
  const xs = rows.map((p) => Number(p.v_mps));
  return {
    fit: {
      title: '目标 v–F 与所选候选',
      x_label: '杆速 v [m/s]', y_label: '阻尼力 F [N]',
      series: [
        { id: 'target', label: '目标曲线', color: '#fbbf24',
          dash: 'dash', width: 2.2, marker: 'circle',
          x: xs, y: rows.map((p) => Number(p.target_F_N)) },
        { id: 'candidate', label: '候选正向曲线', color: '#22d3ee',
          dash: 'solid', width: 2.2, marker: 'none',
          x: xs, y: rows.map((p) => Number(p.predicted_F_N)) },
      ],
      markers: [],
    },
    error: {
      title: '逐点相对误差与容差',
      x_label: '杆速 v [m/s]', y_label: '相对误差 [%]',
      series: [
        { id: 'error', label: '候选误差', color: '#fb7185',
          dash: 'solid', width: 2.0, marker: 'circle',
          x: xs, y: rows.map((p) => Number(p.relative_error_pct)) },
        { id: 'tolerance', label: '容差带', color: '#34d399',
          dash: 'dash', width: 1.5, marker: 'none',
          x: xs, y: rows.map((p) => Number(p.tolerance_pct)) },
      ],
      markers: [],
    },
  };
}

function renderSelectedCandidateCharts() {
  const candidate = selectedOptimizeCandidate();
  if (!candidate) return;
  const charts = candidateChartData(candidate);
  $('c2Card').classList.remove('hidden');
  $('chartsGrid').classList.remove('single');
  renderChart('c1', charts.fit, $('c1Title'));
  renderChart('c2', charts.error, $('c2Title'));
  $('c1Badge').textContent = '目标 / 候选';
  $('c2Badge').textContent = '误差 / 容差';
}

function applySelectedCandidate() {
  const candidate = selectedOptimizeCandidate();
  if (!candidate) return;
  state.layers = candidate.layers.map((l) => ({
    din: Number(l.d_in_mm), dout: Number(l.d_out_mm), t: Number(l.t_mm),
  }));
  renderLayers();
  const rows = candidate.metrics?.points || [];
  if (rows.length >= 2) {
    $('rdMin').value = Math.min(...rows.map((p) => Number(p.v_mps)));
    $('rdMax').value = Math.max(...rows.map((p) => Number(p.v_mps)));
    $('rdPts').value = rows.length;
  }
  setMode('rod', true);
}

function saveSelectedCandidateScheme() {
  const candidate = selectedOptimizeCandidate();
  if (!candidate) return;
  ensureSchemes();
  const id = schemeId('stack');
  const name = `反推-${candidate.pareto_labels?.[0] || candidate.id}`;
  state.project.schemes.shim_stacks.push({
    id,
    name,
    layers: clone(candidate.layers),
    optimization: {
      candidate_id: candidate.id,
      metrics: clone(candidate.metrics || {}),
    },
  });
  // Keep the current input scheme active. projectPayload() synchronizes the
  // active scheme from the editor and would otherwise overwrite the saved
  // candidate with the still-unchanged base stack.
  renderSchemeLists();
  $('projStackName').value = name;
  updateProjectBadge(state.project.path, $('projName').value);
  $('optSaveScheme').textContent = '已保存为方案';
  setTimeout(() => { $('optSaveScheme').textContent = '保存为方案'; }, 1200);
}

/* ------------------------------------------------------------------ */
/* 导入 / 导出                                                         */
/* ------------------------------------------------------------------ */
function exportCase() {
  const payload = {
    schema: 'shimtuner-flow-case/1',
    mode: state.mode,
    input: collect(),
    design: clone(state.design.draft || null),
    summary: state.last ? {
      headline: state.last.headline,
      kpis: state.last.report.kpis,
      lines: state.last.report.lines,
    } : null,
  };
  const text = JSON.stringify(payload, null, 2);
  if (window.shimtuner?.saveText) {
    window.shimtuner.saveText('flow-case.json', text);
  } else {
    const blob = new Blob([text], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'flow-case.json';
    a.click();
  }
}

function importCaseFile(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const data = JSON.parse(reader.result);
      if (data.mode) setMode(data.mode, false);
      state.design.draft = normalizeDesignDraft(data.design);
      applyCase(data.input || data);
      hideError();
      runAnalysis(true);
    } catch (err) {
      showError(`导入失败: ${err.message}`);
    }
  };
  reader.readAsText(file, 'utf-8');
  event.target.value = '';
}

function applyCase(input) {
  const p = input.piston || {};
  const map = { pD: p.d_piston_mm, pRod: p.d_rod_mm, pN: p.n_ports, pW: p.port_width_mm,
    pRad: p.port_radial_mm, pR: p.port_radius_mm,
    pSeat: p.clamp_diameter_mm ?? (p.seat_radius_mm != null ? 2 * p.seat_radius_mm : undefined),
    pDeck: p.deck_height_mm,
    pOuter: p.shim_outer_diameter_mm ?? (p.shim_outer_mm != null ? 2 * p.shim_outer_mm : undefined),
    pBypD: p.bypass_d_mm, pBypN: p.bypass_n,
    cBypCd: p.bypass_Cd };
  const f = input.fluid || {};
  Object.assign(map, { fRho: f.rho, fCst: f.cSt, fBack: f.p_back_MPa,
    fVap: f.p_vapor_kPa, fT: f.T_C, fKv40: f.KV40, fKv100: f.KV100, fVI: f.VI });
  const c = input.coefficients || {};
  Object.assign(map, { cCd: c.C_d, cCf: c.C_f });
  for (const [id, val] of Object.entries(map)) {
    if (val !== undefined && val !== null && $(id)) $(id).value = val;
  }
  if (Array.isArray(input.layers) && input.layers.length) {
    state.layers = input.layers.map((l) => ({
      din: l.d_in_mm, dout: l.d_out_mm, t: l.t_mm,
    }));
    renderLayers();
  }
  if (input.gap) {
    if (input.gap.lift_mm !== undefined) $('gLift').value = input.gap.lift_mm;
    if (input.gap.power !== undefined) $('gPower').value = input.gap.power;
  }
  if (input.operating) {
    if (input.operating.v_max_mps !== undefined) $('oVmax').value = input.operating.v_max_mps;
    if (input.operating.n_points !== undefined) $('oN').value = input.operating.n_points;
    if (input.operating.v_point_mps !== undefined) $('oV').value = input.operating.v_point_mps;
  }
  if (input.iterate) {
    const it = input.iterate;
    const map2 = { itV: it.v_mps, itAlpha: it.alpha, itTol: it.tol_um,
      itMax: it.max_iter, itNr: it.n_radial, itNt: it.n_theta };
    for (const [id, val] of Object.entries(map2)) {
      if (val !== undefined && val !== null) $(id).value = val;
    }
    if (it.nl !== undefined) $('itNl').checked = Boolean(it.nl);
    if (it.window_load !== undefined || it.sector_load !== undefined)
      $('secLoad').checked = Boolean(it.window_load || it.sector_load);
    applyPhysicsFields(it);
  }
  if (input.curve) {
    const cv = input.curve;
    const map3 = { cvMin: cv.v_min_mps, cvMax: cv.v_max_mps,
      cvPts: cv.n_points, rdMin: cv.v_min_mps, rdMax: cv.v_max_mps,
      rdPts: cv.n_points, itAlpha: cv.alpha, itTol: cv.tol_um,
      itMax: cv.max_iter, itNr: cv.n_radial, itNt: cv.n_theta };
    for (const [id, val] of Object.entries(map3)) {
      if (val !== undefined && val !== null) $(id).value = val;
    }
    if (cv.nl !== undefined) $('itNl').checked = Boolean(cv.nl);
    if (cv.window_load !== undefined || cv.sector_load !== undefined)
      $('secLoad').checked = Boolean(cv.window_load || cv.sector_load);
    applyPhysicsFields(cv);
  }
  if (input.target && input.catalog) {
    const target = input.target;
    const catalog = input.catalog;
    $('optDirection').value = target.direction === 'rebound'
      ? 'rebound' : 'compression';
    $('optTol').value = target.tolerance_pct ?? 10;
    $('optOdList').value = (catalog.d_out_mm || []).join(',');
    $('optTList').value = (catalog.t_mm || []).join(',');
    $('optMinLayers').value = catalog.min_layers ?? 1;
    $('optMaxLayers').value = catalog.max_layers ?? 5;
    $('optMaxTotal').value = catalog.max_total_t_mm ?? 2;
    const search = input.search || {};
    $('optEffort').value = search.effort || 'balanced';
    $('optSeed').value = search.seed ?? 20261201;
    $('optMaxEval').value = search.max_evaluations ?? '';
    $('optVerifyK').value = search.verify_top_k ?? '';
    const screen = input.screen || {};
    const verify = input.verify || {};
    $('optScreenNr').value = screen.n_radial ?? 12;
    $('optScreenNt').value = screen.n_theta ?? 12;
    $('optVerifyNr').value = verify.n_radial ?? 16;
    $('optVerifyNt').value = verify.n_theta ?? 12;
    $('optVerifyNl').checked = verify.nl !== false;
    $('optWindowLoad').checked =
      Boolean((verify.window_load ?? screen.window_load));
    const acceleration = input.acceleration || {};
    $('optFastAxisym').checked = acceleration.fast_axisymmetric !== false;
    $('optCacheMode').checked = acceleration.cache !== false;
    const workers = acceleration.workers ?? 1;
    $('optParallel').checked = workers !== 1 && workers !== '1';
    $('optWorkers').value = $('optParallel').checked ? String(workers) : 'auto';
    updateParallelControls();
    state.optimize.target = (target.points || []).map((p) => ({
      v: Number(p.v_mps ?? p.v),
      F: Number(p.F_N ?? p.F),
      weight: Number(p.weight ?? 1),
      tolerance: p.tolerance_pct == null ? null : Number(p.tolerance_pct),
    })).sort((a, b) => a.v - b.v);
    state.optimize.result = null;
    state.optimize.selectedId = null;
    readOptimizeInputs();
    renderTargetRows();
  }
  const vt = input.valve_type || (input.curve && input.curve.valve_type);
  if (vt) setRodValve(vt);
}


/* ------------------------------------------------------------------ */
/* 避震项目 + 方案管理                                                 */
/* ------------------------------------------------------------------ */
const PROJECT_SCHEMA = 'shimtuner-shock-project/1';
const CASE_SCHEMA = 'shimtuner-flow-case/1';
const PROJECT_KNOWN = new Set([
  'name', 'vehicle', 'position', 'valve_type', 'notes',
  'created_at', 'updated_at', 'reserved',
]);

const clone = (v) => JSON.parse(JSON.stringify(v));
const basename = (p) => String(p || '').split(/[\\/]/).pop();
const ACTIVE_KEY = { shim_stacks: 'shim_stack', restrictors: 'restrictor' };

function setRodValve(vt) {
  const v = String(vt || 'mid').toLowerCase();
  const use = v === 'base' ? 'base' : 'mid';
  document.querySelectorAll('input[name="rodValve"]').forEach((el) => {
    el.checked = el.value === use;
  });
  if ($('projValve') && ['mid', 'base', 'both'].includes(v)) {
    $('projValve').value = v;
  }
}

function rodValveValue() {
  const el = document.querySelector('input[name="rodValve"]:checked');
  return el ? el.value : 'mid';
}

function projectMeta() {
  return {
    name: ($('projName')?.value || '').trim(),
    vehicle: ($('projVehicle')?.value || '').trim(),
    position: $('projPos')?.value || 'front',
    valve_type: $('projValve')?.value || 'mid',
    notes: ($('projNotes')?.value || '').trim(),
  };
}

function schemeId(prefix) {
  return prefix + '-' + Date.now().toString(36)
    + Math.random().toString(36).slice(2, 5);
}

function restrictorFromInputs() {
  const p = pistonInput();
  return {
    n_ports: p.n_ports,
    port_width_mm: p.port_width_mm,
    port_radial_mm: p.port_radial_mm,
    port_radius_mm: p.port_radius_mm,
    bypass_d_mm: p.bypass_d_mm,
    bypass_n: p.bypass_n,
    bypass_Cd: p.bypass_Cd,
  };
}

function schemes() { return state.project.schemes; }

function findScheme(kind, id) {
  return (schemes()[kind] || []).find((s) => s.id === id) || null;
}

function ensureSchemes() {
  const s = schemes();
  if (!s.shim_stacks.length) {
    s.shim_stacks.push({
      id: schemeId('stack'), name: '默认阀片组', layers: layersInput(),
    });
  }
  if (!s.restrictors.length) {
    s.restrictors.push({
      id: schemeId('restr'), name: '默认限流孔', piston: restrictorFromInputs(),
    });
  }
  if (!state.project.active.shim_stack) {
    state.project.active.shim_stack = s.shim_stacks[0].id;
  }
  if (!state.project.active.restrictor) {
    state.project.active.restrictor = s.restrictors[0].id;
  }
  renderSchemeLists();
}

function syncActiveScheme(kind) {
  const id = state.project.active[ACTIVE_KEY[kind]];
  const scheme = findScheme(kind, id);
  if (!scheme) return;
  if (kind === 'shim_stacks') scheme.layers = layersInput();
  else scheme.piston = restrictorFromInputs();
}

function applyShimScheme(scheme) {
  if (!scheme || !Array.isArray(scheme.layers)) return;
  state.layers = scheme.layers.map((l) => ({
    din: Number(l.d_in_mm), dout: Number(l.d_out_mm), t: Number(l.t_mm),
  }));
  renderLayers();
}

function applyRestrictorScheme(scheme) {
  if (!scheme || !scheme.piston) return;
  const p = scheme.piston;
  const map = {
    pN: p.n_ports, pW: p.port_width_mm, pRad: p.port_radial_mm,
    pR: p.port_radius_mm, pBypD: p.bypass_d_mm, pBypN: p.bypass_n,
    cBypCd: p.bypass_Cd,
  };
  for (const [id, val] of Object.entries(map)) {
    if (val !== undefined && val !== null && $(id)) $(id).value = val;
  }
}

function applyActiveSchemes() {
  applyShimScheme(findScheme('shim_stacks', state.project.active.shim_stack));
  applyRestrictorScheme(findScheme('restrictors', state.project.active.restrictor));
}

function renderSchemeLists() {
  const fill = (el, list, activeId) => {
    if (!el) return;
    el.innerHTML = '';
    for (const s of list) {
      const opt = document.createElement('option');
      opt.value = s.id;
      opt.textContent = s.name || s.id;
      el.appendChild(opt);
    }
    if (activeId) el.value = activeId;
  };
  fill($('projStackList'), schemes().shim_stacks,
       state.project.active.shim_stack);
  fill($('projRestrictList'), schemes().restrictors,
       state.project.active.restrictor);
}

function selectScheme(kind, id, doRun = true) {
  if (!findScheme(kind, id)) return;
  syncActiveScheme(kind);
  state.project.active[ACTIVE_KEY[kind]] = id;
  applyActiveSchemes();
  renderSchemeLists();
  invalidateOptimizeForModelChange();
  if (doRun && state.autoRun) scheduleRun();
}

function addOrUpdateScheme(kind) {
  const isStack = kind === 'shim_stacks';
  const nameEl = isStack ? $('projStackName') : $('projRestrictName');
  const name = (nameEl.value || '').trim();
  const list = schemes()[kind];
  let scheme = findScheme(kind, state.project.active[ACTIVE_KEY[kind]]);
  if (name) {
    scheme = isStack
      ? { id: schemeId('stack'), name, layers: layersInput() }
      : { id: schemeId('restr'), name, piston: restrictorFromInputs() };
    list.push(scheme);
  } else if (scheme) {
    if (isStack) scheme.layers = layersInput();
    else scheme.piston = restrictorFromInputs();
  } else {
    scheme = isStack
      ? { id: schemeId('stack'), name: '阀片组方案', layers: layersInput() }
      : { id: schemeId('restr'), name: '限流孔方案',
          piston: restrictorFromInputs() };
    list.push(scheme);
  }
  state.project.active[ACTIVE_KEY[kind]] = scheme.id;
  nameEl.value = '';
  renderSchemeLists();
}

function deleteScheme(kind) {
  const list = schemes()[kind];
  if (list.length <= 1) return;
  const id = state.project.active[ACTIVE_KEY[kind]];
  const idx = list.findIndex((s) => s.id === id);
  if (idx < 0) return;
  list.splice(idx, 1);
  state.project.active[ACTIVE_KEY[kind]] = list[0].id;
  applyActiveSchemes();
  renderSchemeLists();
  if (state.autoRun) scheduleRun();
}

function updateProjectBadge(path, name) {
  const badge = $('projectBadge');
  if (!badge) return;
  const rawName = name || ($('projName')?.value || '').trim();
  if (path) {
    badge.textContent = basename(path);
    badge.classList.add('ok');
  } else {
    badge.textContent = rawName ? '未保存' : '未命名项目';
    badge.classList.remove('ok');
  }
  const reservedN = Object.keys(state.project.reserved || {}).length;
  badge.title = [
    path ? `文件：${path}` : '尚未保存到项目文件',
    `预留字段：${reservedN} 项`,
    '打开项目时读取项目信息与预留字段',
  ].join('\n');
  document.title = rawName
    ? `${rawName} · ShimTuner Flow Studio`
    : 'ShimTuner Flow Studio';
}

function projectPayload() {
  ensureSchemes();
  syncActiveScheme('shim_stacks');
  syncActiveScheme('restrictors');
  const meta = projectMeta();
  const now = new Date().toISOString();
  const project = {
    ...(state.project.extra || {}),
    ...meta,
    created_at: state.project.createdAt || now,
    updated_at: now,
    reserved: clone(state.project.reserved || {}),
  };
  for (const k of Object.keys(project)) {
    if (!PROJECT_KNOWN.has(k) && k !== 'created_at' && k !== 'updated_at') {
      state.project.extra[k] = clone(project[k]);
    }
  }
  return {
    schema: PROJECT_SCHEMA,
    project,
    schemes: {
      shim_stacks: clone(schemes().shim_stacks),
      restrictors: clone(schemes().restrictors),
    },
    active_schemes: clone(state.project.active),
    case: {
      schema: CASE_SCHEMA,
      mode: state.mode,
      valve_type: rodValveValue(),
      input: collect(),
      design: clone(state.design.draft || null),
      summary: state.last ? {
        headline: state.last.headline,
        kpis: state.last.report.kpis,
      } : null,
    },
  };
}

function applyProject(data, filePath) {
  if (!data || typeof data !== 'object') {
    throw new Error('项目文件内容不是 JSON 对象');
  }
  const caseData = data.case || {};
  const input = caseData.input || data.input || {};
  if (data.schema === CASE_SCHEMA || (!data.project && data.input)) {
    state.design.draft = normalizeDesignDraft(
      caseData.design || data.design || data.valve_design);
    applyCase(input);
    if (data.mode) setMode(data.mode, false);
    if (data.valve_type) setRodValve(data.valve_type);
    state.project.path = filePath || state.project.path;
    updateProjectBadge(filePath, '');
    if (state.mode === 'optimize') prepareOptimizeMode();
    else if (state.autoRun) scheduleRun();
    return;
  }
  const proj = data.project || {};
  $('projName').value = proj.name ?? '';
  $('projVehicle').value = proj.vehicle ?? '';
  $('projPos').value = ['front', 'rear', 'other'].includes(proj.position)
    ? proj.position : 'front';
  $('projValve').value = ['mid', 'base', 'both'].includes(proj.valve_type)
    ? proj.valve_type : 'mid';
  $('projNotes').value = proj.notes ?? '';
  state.project.path = filePath || null;
  state.project.createdAt = proj.created_at || null;
  state.project.reserved = (proj.reserved && typeof proj.reserved === 'object')
    ? clone(proj.reserved) : {};
  state.project.extra = {};
  for (const k of Object.keys(proj)) {
    if (!PROJECT_KNOWN.has(k) && k !== 'created_at' && k !== 'updated_at') {
      state.project.extra[k] = clone(proj[k]);
    }
  }

  // 方案：优先读 schemes；旧项目从当前 case 生成一套默认方案
  const sc = data.schemes || {};
  state.project.schemes.shim_stacks = Array.isArray(sc.shim_stacks)
    ? clone(sc.shim_stacks) : [];
  state.project.schemes.restrictors = Array.isArray(sc.restrictors)
    ? clone(sc.restrictors) : [];
  state.project.active = {
    shim_stack: data.active_schemes?.shim_stack || null,
    restrictor: data.active_schemes?.restrictor || null,
  };
  if (!state.project.schemes.shim_stacks.length) {
    state.project.schemes.shim_stacks.push({
      id: schemeId('stack'),
      name: '默认阀片组',
      layers: Array.isArray(input.layers) && input.layers.length
        ? clone(input.layers) : layersInput(),
    });
  }
  if (!state.project.schemes.restrictors.length) {
    state.project.schemes.restrictors.push({
      id: schemeId('restr'),
      name: '默认限流孔',
      piston: input.piston ? clone(input.piston) : restrictorFromInputs(),
    });
  }
  if (!findScheme('shim_stacks', state.project.active.shim_stack)) {
    state.project.active.shim_stack = state.project.schemes.shim_stacks[0].id;
  }
  if (!findScheme('restrictors', state.project.active.restrictor)) {
    state.project.active.restrictor = state.project.schemes.restrictors[0].id;
  }

  if (caseData.mode) setMode(caseData.mode, false);
  state.design.draft = normalizeDesignDraft(
    caseData.design || data.design || data.valve_design);
  setRodValve(proj.valve_type || caseData.valve_type
    || (input.curve && input.curve.valve_type) || rodValveValue());
  applyCase(input);
  applyActiveSchemes();
  renderSchemeLists();
  updateProjectBadge(filePath, proj.name);
  if (state.mode === 'optimize') prepareOptimizeMode();
  else if (state.autoRun) scheduleRun();
}

function newProject() {
  if (state.running) {
    showError(new Error('逆优化任务运行中，不能新建项目'));
    return;
  }
  state.project.path = null;
  state.project.createdAt = null;
  state.project.reserved = {};
  state.project.extra = {};
  state.project.schemes = { shim_stacks: [], restrictors: [] };
  state.project.active = { shim_stack: null, restrictor: null };
  clearTimeout(state.optimize.pollTimer);
  state.optimize.target = [];
  state.optimize.result = null;
  state.optimize.selectedId = null;
  state.optimize.jobId = null;
  state.optimize.modelSignature = null;
  state.design.draft = null;
  state.resultStale = false;
  clearResultStale();
  state.last = null;
  renderTargetRows();
  $('projName').value = '';
  $('projVehicle').value = '';
  $('projPos').value = 'front';
  $('projValve').value = 'mid';
  $('projNotes').value = '';
  setRodValve('mid');
  ensureSchemes();
  updateProjectBadge(null, '');
  refreshProjectList();
  if (state.mode === 'optimize') prepareOptimizeMode();
}

async function saveProject(saveAs = false) {
  ensureSchemes();
  const payload = projectPayload();
  const name = payload.project.name || 'shock-project';
  const text = JSON.stringify(payload, null, 2);
  if (!window.shimtuner?.projectSave) {
    showError(new Error('当前环境不支持项目文件保存'));
    return;
  }
  const res = await window.shimtuner.projectSave(
    name, text, saveAs ? null : state.project.path);
  if (!res.ok) return;
  state.project.path = res.path;
  updateProjectBadge(res.path, payload.project.name);
  await refreshProjectList();
  hideError();
}

async function openProjectFromDialog() {
  if (!window.shimtuner?.projectOpen) {
    showError(new Error('当前环境不支持项目文件打开'));
    return;
  }
  const res = await window.shimtuner.projectOpen();
  if (!res.ok) return;
  try {
    applyProject(JSON.parse(res.content), res.path);
    hideError();
  } catch (err) {
    showError(err);
  }
}

async function openProjectPath(filePath) {
  if (!filePath || !window.shimtuner?.projectOpen) return;
  const res = await window.shimtuner.projectOpen(filePath);
  if (!res.ok) return;
  try {
    applyProject(JSON.parse(res.content), res.path);
    hideError();
  } catch (err) {
    showError(err);
  }
}

async function refreshProjectList() {
  const sel = $('projList');
  if (!sel) return;
  if (!window.shimtuner?.projectList) {
    sel.innerHTML = '<option value="">（仅桌面端支持项目目录）</option>';
    return;
  }
  const res = await window.shimtuner.projectList();
  sel.innerHTML = '';
  if (!res.ok || !res.items.length) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = '（项目目录为空）';
    sel.appendChild(opt);
    return;
  }
  for (const item of res.items) {
    const opt = document.createElement('option');
    opt.value = item.path;
    opt.textContent = item.name;
    sel.appendChild(opt);
  }
}

function wireProjectUi() {
  $('projNew')?.addEventListener('click', newProject);
  $('projOpen')?.addEventListener('click', openProjectFromDialog);
  $('projSave')?.addEventListener('click', saveProject);
  $('projSaveAs')?.addEventListener('click', () => saveProject(true));
  $('projRefresh')?.addEventListener('click', refreshProjectList);
  $('projOpenList')?.addEventListener('click', () => {
    const p = $('projList')?.value;
    if (p) openProjectPath(p);
  });
  $('projList')?.addEventListener('change', () => {});
  $('projStackList')?.addEventListener('change', (ev) => {
    selectScheme('shim_stacks', ev.target.value);
  });
  $('projRestrictList')?.addEventListener('change', (ev) => {
    selectScheme('restrictors', ev.target.value);
  });
  $('projStackAdd')?.addEventListener('click', () => addOrUpdateScheme('shim_stacks'));
  $('projRestrictAdd')?.addEventListener('click', () => addOrUpdateScheme('restrictors'));
  $('projStackDel')?.addEventListener('click', () => deleteScheme('shim_stacks'));
  $('projRestrictDel')?.addEventListener('click', () => deleteScheme('restrictors'));
  ['projName', 'projVehicle', 'projPos', 'projValve', 'projNotes'].forEach((id) => {
    $(id)?.addEventListener('change', () => updateProjectBadge(
      state.project.path, $('projName').value));
  });
}

window.__shimtunerProject = {
  payload: projectPayload,
  apply: applyProject,
  meta: projectMeta,
  schemes: () => clone(schemes()),
};

window.__shimtunerDesign = {
  draft: () => clone(state.design.draft || null),
  setDraft(raw) {
    state.design.draft = normalizeDesignDraft(raw);
    return state.design.draft;
  },
  open: () => $('designBtn').click(),
  input: pistonInput,
};

window.__shimtunerOptimize = {
  prepare: prepareOptimizeMode,
  run: startOptimization,
  parseCsv: parseTargetCsv,
  selected: () => clone(selectedOptimizeCandidate()),
  applyLayers(layers) {
    if (!Array.isArray(layers) || !layers.length) return false;
    state.layers = layers.map((l) => ({
      din: Number(l.d_in_mm),
      dout: Number(l.d_out_mm),
      t: Number(l.t_mm),
    }));
    renderLayers();
    setMode('rod', true);
    return true;
  },
  async runLowBudget() {
    $('optEffort').value = 'fast';
    $('optMaxEval').value = '20';
    $('optVerifyK').value = '2';
    $('optScreenNr').value = '8';
    $('optScreenNt').value = '8';
    $('optVerifyNr').value = '8';
    $('optVerifyNt').value = '8';
    $('optVerifyNl').checked = false;
    $('optCacheMode').checked = true;
    updateParallelControls();
    readOptimizeInputs();
    await resetTargetFromCurrent();
    await startOptimization();
  },
};

function copyReport() {
  if (!state.last) return;
  const res = state.last;
  const lines = [res.headline, '', ...res.report.kpis.map(
    (k) => `${k.label}: ${k.value}  (${k.hint || ''})`), ''];
  if (res.report.warnings.length) {
    lines.push('警告:', ...res.report.warnings.map((w) => `  - ${w}`), '');
  }
  lines.push(...res.report.lines, '', '备注:', ...res.report.notes.map((n) => `  - ${n}`));
  const text = lines.join('\n');
  if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text);
  else window.shimtuner?.saveText('flow-report.txt', text);
}

/* ------------------------------------------------------------------ */
/* 状态 / 错误                                                         */
/* ------------------------------------------------------------------ */
function setBackendStatus(payload) {
  const pill = $('backendPill');
  const ok = payload.status === 'running';
  pill.classList.toggle('ok', ok);
  pill.classList.toggle('bad', !ok && payload.status === 'error');
  pill.querySelector('span').textContent = ok ? '后端就绪' : (payload.message || '连接中…');
  $('backendDetail').textContent = payload.url ? `API ${payload.url}` : '';
  $('pythonDetail').textContent = payload.python || '';
}

async function restartBackend() {
  if (!window.shimtuner) return;
  setBackendStatus({ status: 'starting', message: '重启中…' });
  const info = await window.shimtuner.restartBackend();
  state.appInfo = info;
  if (info.url) state.baseUrl = info.url;
  setBackendStatus(info);
  runAnalysis(true);
}

function showError(message) {
  $('errorBanner').classList.remove('hidden');
  $('errorText').textContent = message;
  $('elapsedBadge').textContent = '—';
}

function hideError() {
  $('errorBanner').classList.add('hidden');
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
