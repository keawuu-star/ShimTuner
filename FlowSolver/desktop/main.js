'use strict';

const { app, BrowserWindow, dialog, ipcMain } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');          // FlowSolver/
const IS_WIN = process.platform === 'win32';
const __dbgFile = process.env.SHIMTUNER_DEBUG_LOG;
function __dbg(msg) {
  if (!__dbgFile) return;
  try {
    require('fs').appendFileSync(__dbgFile,
      new Date().toISOString() + ' ' + msg + '\n');
  } catch { /* ignore */ }
}
__dbg('boot argv=' + JSON.stringify(process.argv)
  + ' cwd=' + process.cwd() + ' runAsNode=' + process.env.ELECTRON_RUN_AS_NODE);
process.on('uncaughtException', (e) => __dbg('uncaught ' + (e && e.stack || e)));
process.on('unhandledRejection', (e) => __dbg('rejection ' + (e && e.stack || e)));

const SMOKE = process.argv.includes('--smoke-test');
const SMOKE_ITERATE = process.argv.includes('--smoke-iterate');
const SMOKE_CURVE = process.argv.includes('--smoke-curve');
const SMOKE_ROD = process.argv.includes('--smoke-rod');
const SMOKE_OPTIMIZE = process.argv.includes('--smoke-optimize');
const SMOKE_DESIGN = process.argv.includes('--smoke-design');
const SMOKE_PROJECT = process.argv.includes('--smoke-project');
const SMOKE_MODELS = process.argv.includes('--smoke-models');

let win = null;
let backend = null;                                  // { child, url, port, python }
let quitting = false;

const state = {
  status: 'starting',
  message: '正在启动数值后端…',
  url: null,
  python: null,
  log: '',
};

function snapshot() {
  return { ...state };
}

function broadcast() {
  if (win && !win.isDestroyed()) {
    win.webContents.send('backend:status', snapshot());
  }
}

function setState(patch) {
  Object.assign(state, patch);
  broadcast();
}

function logChunk(chunk) {
  state.log = (state.log + String(chunk)).slice(-8000);
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function pythonCandidates() {
  const list = [];
  if (process.env.SHIMTUNER_PYTHON) {
    list.push({ command: process.env.SHIMTUNER_PYTHON, args: [], source: 'SHIMTUNER_PYTHON' });
  }
  const venvs = [
    { dir: path.join(ROOT, '.venv'), source: 'FlowSolver/.venv' },
    { dir: path.join(ROOT, '..', '.venv'), source: '仓库根 .venv' },
  ];
  for (const { dir, source } of venvs) {
    const exe = path.join(dir, IS_WIN ? 'Scripts\\python.exe' : 'bin/python');
    if (fs.existsSync(exe)) list.push({ command: exe, args: [], source });
  }
  if (IS_WIN) {
    list.push({ command: 'py', args: ['-3'], source: 'PATH (py -3)' });
  }
  list.push({ command: IS_WIN ? 'python' : 'python3', args: [], source: 'PATH' });
  return list;
}

const PREFLIGHT = 'import numpy, scipy, fastapi, uvicorn';

function probePython(candidate) {
  const res = spawnSync(candidate.command,
    [...candidate.args, '-c', PREFLIGHT],
    { encoding: 'utf8', timeout: 20000, windowsHide: true });
  if (res.error) return { ok: false, error: res.error.message };
  if (res.status !== 0) {
    return { ok: false, error: (res.stderr || res.stdout || `exit ${res.status}`).trim() };
  }
  return { ok: true };
}

function resolvePython() {
  const errors = [];
  for (const candidate of pythonCandidates()) {
    if (path.isAbsolute(candidate.command) && !fs.existsSync(candidate.command)) {
      errors.push(`${candidate.source}: 不存在 (${candidate.command})`);
      continue;
    }
    const probe = probePython(candidate);
    if (probe.ok) return { candidate, errors };
    errors.push(`${candidate.source}: ${probe.error.split('\n').slice(-1)[0]}`);
  }
  const err = new Error(
    '未找到可用的 Python 环境 (需要 numpy / scipy / fastapi / uvicorn)。\n' +
    '请在项目目录创建 .venv 并安装 FlowSolver/requirements-ui.txt, ' +
    '或设置环境变量 SHIMTUNER_PYTHON 指向解释器。\n\n' + errors.join('\n'));
  err.details = errors;
  throw err;
}

async function waitForHealth(url, timeoutMs, child) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child.exitCode !== null || child.signalCode) {
      throw new Error(`后端进程已退出 (code ${child.exitCode})\n${state.log.slice(-2500)}`);
    }
    try {
      const res = await fetch(`${url}/api/health`, {
        signal: AbortSignal.timeout(1500),
      });
      if (res.ok) return await res.json();
    } catch {
      /* 还没就绪 */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`后端启动超时 (${Math.round(timeoutMs / 1000)} s)\n${state.log.slice(-2500)}`);
}

function stopBackend() {
  const child = backend?.child;
  backend = null;
  if (child && child.exitCode === null) {
    try { child.kill(); } catch { /* 进程已退出 */ }
  }
}

async function startBackend() {
  stopBackend();
  setState({ status: 'starting', message: '正在启动数值后端…', url: null, log: '' });

  let resolved;
  try {
    resolved = resolvePython();
  } catch (err) {
    setState({ status: 'error', message: err.message, log: err.message });
    throw err;
  }

  const port = await getFreePort();
  const url = `http://127.0.0.1:${port}`;
  const { command, args, source } = resolved.candidate;

  const child = spawn(command,
    [...args, '-m', 'backend', '--host', '127.0.0.1', '--port', String(port)],
    {
      cwd: ROOT,
      env: {
        ...process.env,
        PYTHONIOENCODING: 'utf-8',
        PYTHONUNBUFFERED: '1',
        PYTHONPATH: ROOT,
      },
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    });

  backend = { child, url, port, python: `${source}: ${command}` };
  child.stdout.setEncoding('utf8');
  child.stderr.setEncoding('utf8');
  child.stdout.on('data', logChunk);
  child.stderr.on('data', logChunk);
  child.on('exit', (code) => {
    if (quitting || backend?.child !== child) return;
    setState({
      status: 'error',
      message: `数值后端意外退出 (code ${code})`,
      url: null,
    });
  });

  try {
    const health = await waitForHealth(url, 60000, child);
    setState({
      status: 'running',
      message: `数值后端就绪 · v${health.version}`,
      url,
      python: `${source}: ${command}`,
    });
    return { ...snapshot(), health };
  } catch (err) {
    stopBackend();
    setState({ status: 'error', message: err.message, url: null });
    throw err;
  }
}

function backendInfo() {
  return {
    ...snapshot(),
    app: {
      version: app.getVersion(),
      electron: process.versions.electron,
      node: process.versions.node,
      chrome: process.versions.chrome,
      platform: process.platform,
      root: ROOT,
    },
  };
}

function createWindow(onLoaded) {
  win = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    backgroundColor: '#070b14',
    title: 'ShimTuner · Flow Studio（流道-压力场）',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  if (!SMOKE) win.once('ready-to-show', () => win.show());
  win.on('closed', () => { win = null; });
  if (onLoaded) win.webContents.once('did-finish-load', onLoaded);
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
}

async function waitForRendererReady(timeoutMs, predicate) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const ready = await win.webContents.executeJavaScript(
        'window.__shimtunerState ? window.__shimtunerState() : null');
      if (ready && ready.error) return ready;
      if (ready && ready.ready && (!predicate || predicate(ready))) return ready;
    } catch {
      /* 页面尚在加载 */
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return null;
}

ipcMain.handle('backend:info', () => backendInfo());
ipcMain.handle('backend:restart', async () => {
  try {
    await startBackend();
  } catch {
    /* 状态已通过事件广播 */
  }
  return backendInfo();
});

const PROJECT_FILTERS = [
  { name: 'ShimTuner 项目 (JSON)', extensions: ['json', 'stjson'] },
  { name: '所有文件', extensions: ['*'] },
];

function projectDir() {
  return path.join(app.getPath('documents'), 'ShimTunerProjects');
}

function ensureProjectDir() {
  const dir = projectDir();
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

ipcMain.handle('project:list', async () => {
  const dir = projectDir();
  try {
    fs.mkdirSync(dir, { recursive: true });
    const items = fs.readdirSync(dir)
      .filter((n) => /\.(json|stjson)$/i.test(n))
      .map((n) => {
        const full = path.join(dir, n);
        const st = fs.statSync(full);
        return { name: n, path: full, mtime: st.mtimeMs };
      })
      .sort((a, b) => b.mtime - a.mtime);
    return { ok: true, dir, items };
  } catch (err) {
    return { ok: false, dir, items: [], error: String(err) };
  }
});

ipcMain.handle('project:open', async (_event, opts) => {
  let filePath = opts && opts.path;
  if (!filePath) {
    const result = await dialog.showOpenDialog(win, {
      title: '打开避震项目',
      defaultPath: projectDir(),
      properties: ['openFile'],
      filters: PROJECT_FILTERS,
    });
    if (result.canceled || result.filePaths.length === 0) return { ok: false };
    filePath = result.filePaths[0];
  }
  try {
    const content = fs.readFileSync(filePath, 'utf8');
    return { ok: true, path: filePath, content };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

ipcMain.handle('project:save', async (_event, { name, text, path: target }) => {
  let filePath = target;
  if (!filePath) {
    const dir = ensureProjectDir();
    const safe = String(name || 'shock-project').replace(/[\\/:*?"<>|]/g, '_');
    const result = await dialog.showSaveDialog(win, {
      title: '保存避震项目',
      defaultPath: path.join(dir, safe.endsWith('.json') ? safe : safe + '.json'),
      filters: PROJECT_FILTERS,
    });
    if (result.canceled || !result.filePath) return { ok: false };
    filePath = result.filePath;
  }
  try {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, text, 'utf8');
    return { ok: true, path: filePath };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

ipcMain.handle('app:save-text', async (_event, { name, text }) => {
  const result = await dialog.showSaveDialog(win, {
    title: '导出 FlowSolver 工况',
    defaultPath: name || 'shim-stack.json',
    filters: [{ name: 'JSON', extensions: ['json'] }],
  });
  if (result.canceled || !result.filePath) return { ok: false };
  fs.writeFileSync(result.filePath, text, 'utf8');
  return { ok: true, path: result.filePath };
});

ipcMain.handle('app:open-text', async () => {
  const result = await dialog.showOpenDialog(win, {
    title: '导入 FlowSolver 工况',
    properties: ['openFile'],
    filters: [{ name: 'JSON', extensions: ['json'] }],
  });
  if (result.canceled || result.filePaths.length === 0) return { ok: false };
  const content = fs.readFileSync(result.filePaths[0], 'utf8');
  return { ok: true, path: result.filePaths[0], content };
});

app.whenReady().then(async () => {
  __dbg('whenReady');
  try {
    await startBackend();
    __dbg('backend ok url=' + (state.url || '-'));
  } catch (err) {
    __dbg('backend fail ' + (err && err.stack || err));
    if (SMOKE) {
      console.log(JSON.stringify({ ok: false, state: snapshot() }, null, 2));
      app.exit(1);
      return;
    }
  }

  if (SMOKE) {
    if (state.status !== 'running') {
      console.log(JSON.stringify({ ok: false, state: snapshot() }, null, 2));
      app.exit(1);
      return;
    }
    createWindow(async () => {
      let result = await waitForRendererReady(90000);
      const smokeMode = SMOKE_ROD ? 'rod'
        : SMOKE_CURVE ? 'curve' : SMOKE_OPTIMIZE ? 'optimize'
          : SMOKE_ITERATE ? 'iterate' : null;
      if (smokeMode && result && result.ready && !result.error) {
        try {
          await win.webContents.executeJavaScript(
            `document.querySelector('.solver-btn[data-mode="${smokeMode}"]').click(); true`);
          result = await waitForRendererReady(240000,
            (s) => s.solver === smokeMode);
        } catch (err) {
          result = { ready: false, error: String(err) };
        }
      }
      let optimize = null;
      if (SMOKE_OPTIMIZE && result && result.ready && !result.error) {
        try {
          const editorActions = await win.webContents.executeJavaScript(`(() => {
            const rows = () => document.querySelectorAll(
              '#optTargetRows .target-point-row').length;
            const before = rows();
            document.getElementById('optAddPoint').click();
            const added = rows();
            const last = document.querySelector(
              '#optTargetRows .target-point-row:last-child button');
            if (last) last.click();
            const restored = rows();
            const parallel = document.getElementById('optParallel');
            parallel.checked = true;
            parallel.dispatchEvent(new Event('change', { bubbles: true }));
            const workerEnabled = !document.getElementById('optWorkers').disabled;
            const workers = document.getElementById('optWorkers');
            workers.value = '2';
            workers.dispatchEvent(new Event('input', { bubbles: true }));
            const numericWorker = window.__shimtunerProject.payload()
              .case.input.acceleration?.workers === 2;
            return {
              ok: added === before + 1 && restored === before
                && workerEnabled && numericWorker,
              before, added, restored, workerEnabled, numericWorker,
            };
          })()`);
          await win.webContents.executeJavaScript(
            'window.__shimtunerOptimize.runLowBudget()');
          const runState = await win.webContents.executeJavaScript(`(() => ({
            disabled: document.getElementById('pD').disabled
              && document.getElementById('runBtn').disabled,
            cancelVisible: !document.getElementById('optCancel')
              .classList.contains('hidden')
          }))()`);
          const optimizeResult = await waitForRendererReady(240000,
            (s) => s.solver === 'optimize' && s.candidateCount > 0);
          if (optimizeResult && process.env.OPTIMIZE_SHOT) {
            try {
              win.show();
              await new Promise((r) => setTimeout(r, 500));
              const image = await win.webContents.capturePage();
              require('fs').writeFileSync(process.env.OPTIMIZE_SHOT,
                image.toPNG());
            } catch (err) {
              console.error('optimize screenshot failed', err);
            }
          }
          let actions = null;
          if (optimizeResult && optimizeResult.ready && !optimizeResult.error) {
            actions = await win.webContents.executeJavaScript(`(() => {
              const row = document.querySelector('#optCandidateRows tr');
              if (!row) return { ok: false, error: 'candidate row missing' };
              row.click();
              const projectBefore = window.__shimtunerProject.payload();
              const before = projectBefore.schemes.shim_stacks.length;
              const executionText = document.getElementById(
                'optExecutionMeta').textContent;
              const executionMetaOk = executionText.includes('workers=2')
                && executionText.includes('缓存');
              const projectShape = projectBefore.case.mode === 'optimize'
                && projectBefore.case.input.target?.points?.length >= 3
                && Array.isArray(projectBefore.case.input.catalog?.d_out_mm)
                && projectBefore.case.input.search?.effort
                && projectBefore.case.input.acceleration?.workers === 2
                && projectBefore.case.input.acceleration?.cache === true;
              const candidate = window.__shimtunerOptimize.selected();
              document.getElementById('optSaveScheme').click();
              const savedProject = window.__shimtunerProject.payload();
              const after = savedProject.schemes.shim_stacks.length;
              const savedStack = savedProject.schemes.shim_stacks[after - 1];
              const savedContent = Boolean(savedStack
                && JSON.stringify(savedStack.layers)
                  === JSON.stringify(candidate.layers));
              const pd = document.getElementById('pD');
              const originalPiston = pd.value;
              pd.value = String(Number(originalPiston) + 1);
              pd.dispatchEvent(new Event('input', { bubbles: true }));
              const invalidated = window.__shimtunerState().candidateCount === 0
                && document.querySelectorAll('#optCandidateRows tr').length === 0;
              pd.value = originalPiston;
              pd.dispatchEvent(new Event('input', { bubbles: true }));
              window.__shimtunerProject.apply(
                JSON.parse(JSON.stringify(savedProject)),
                '/tmp/optimize-roundtrip.json');
              const roundtrip = window.__shimtunerProject.payload();
              const roundtripOk = roundtrip.case.mode === 'optimize'
                && roundtrip.case.input.target?.points?.length
                  === projectBefore.case.input.target?.points?.length
                && roundtrip.case.input.catalog?.d_out_mm?.length
                  === projectBefore.case.input.catalog?.d_out_mm?.length
                && roundtrip.case.input.search?.seed
                  === projectBefore.case.input.search?.seed
                && JSON.stringify(roundtrip.case.input.acceleration)
                  === JSON.stringify(projectBefore.case.input.acceleration);
              window.__shimtunerProject.apply(
                JSON.parse(JSON.stringify(savedProject.case)),
                '/tmp/optimize-case.json');
              const caseRoundtrip = window.__shimtunerProject.payload();
              const caseRoundtripOk = caseRoundtrip.case.mode === 'optimize'
                && caseRoundtrip.case.input.target?.points?.length
                  === projectBefore.case.input.target?.points?.length;
              const csvRows = window.__shimtunerOptimize.parseCsv(
                'v_mps,F_N\\n0.05,60\\n0.15,140\\n0.25,220');
              const applied = window.__shimtunerOptimize.applyLayers(
                candidate.layers);
              return {
                ok: after === before + 1 && savedContent && invalidated
                  && executionMetaOk
                  && csvRows.length === 3 && projectShape
                  && roundtripOk && caseRoundtripOk && applied
                  && window.__shimtunerState().solver === 'rod',
                savedScheme: after === before + 1,
                savedContent,
                invalidated,
                executionMetaOk,
                csvParsed: csvRows.length === 3,
                projectShape: Boolean(projectShape),
                roundtripOk: Boolean(roundtripOk),
                caseRoundtripOk: Boolean(caseRoundtripOk),
                applied: window.__shimtunerState().solver === 'rod',
                executionText,
                acceleration:
                  projectBefore.case.input.acceleration || null,
              };
            })()`);
          }
          if (actions && actions.applied) {
            const appliedState = await waitForRendererReady(
              240000, (s) => s.solver === 'rod');
            actions.appliedReady = Boolean(appliedState && appliedState.ready);
          }
          optimize = {
            ok: Boolean(optimizeResult && optimizeResult.ready
              && optimizeResult.candidateCount > 0
              && editorActions.ok && runState.disabled && runState.cancelVisible
              && actions && actions.ok && actions.appliedReady),
            candidates: optimizeResult?.candidateCount || 0,
            headline: optimizeResult?.headline || null,
            editorActions,
            runState,
            actions,
          };
          result = optimizeResult;
        } catch (err) {
          optimize = { ok: false, error: String(err) };
        }
      }
      let design = null;
      if (SMOKE_DESIGN && result && result.ready && !result.error) {
        try {
          design = await win.webContents.executeJavaScript(`(async () => {
            const byId = (id) => document.getElementById(id);
            const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
            const initial = window.__shimtunerState();
            const btn = byId('designBtn');
            if (!btn) return { ok: false, error: 'designBtn missing' };
            btn.click();
            await wait(80);
            const overlay = byId('designOverlay');
            const visible = !overlay.classList.contains('hidden');
            byId('designDemo').click();
            const rows = [...document.querySelectorAll('#designParams tr')]
              .map((r) => r.textContent.replace(/\s+/g, ' ').trim());
            // 工程图 tab：切换后画布/面板可见，再切回草图
            byId('designTabDrawing').click();
            const drawingTab = byId('designTabDrawing').classList.contains('active');
            const drawingPanel = byId('designDrawingPanel')
              && !byId('designDrawingPanel').hidden;
            byId('designTabSketch').click();
            // 操作逻辑：清空 → 撤销恢复 → 从当前参数生成
            const countRows = () => document.querySelectorAll('#designParams tr').length;
            byId('designClear').click();
            const clearedRows = countRows();
            const clearedDisabled = byId('designApply').disabled;
            byId('designUndo').click();
            const undoneRows = countRows();
            const undoneEnabled = !byId('designApply').disabled;
            byId('designFromCurrent').click();
            const fromRows = countRows();
            const fromEnabled = !byId('designApply').disabled;
            // 参数 -> 草图；等待超过自动计算防抖时间，确认没有后台求解。
            const pistonInput = byId('designParam_d_piston_mm');
            pistonInput.value = '47';
            pistonInput.dispatchEvent(new Event('input', { bubbles: true }));
            pistonInput.dispatchEvent(new Event('change', { bubbles: true }));
            document.body.dispatchEvent(new KeyboardEvent('keydown', {
              key: 'Enter', ctrlKey: true, bubbles: true,
            }));
            await wait(900);
            const afterEdit = window.__shimtunerState();
            const editedDraft = window.ValveDesign.getDraft();
            const editedOuter = editedDraft.sketch.shapes
              .find((s) => s.role === 'piston_outer');
            const noAutoRun = afterEdit.elapsedMs === initial.elapsedMs
              && !afterEdit.running;
            // 关闭再打开应恢复同一份 CAD 草稿，而不是清空。
            byId('designClose').click();
            await wait(80);
            btn.click();
            await wait(100);
            const reopenedValue = Number(
              byId('designParam_d_piston_mm').value);
            const reopenedDraft = window.ValveDesign.getDraft();
            const reopenedOuter = reopenedDraft.sketch.shapes
              .find((s) => s.role === 'piston_outer');
            // 真实指针链路：拖动同心圆改半径，再撤销回到原值。
            const canvas = byId('designCanvas');
            const canvasRect = canvas.getBoundingClientRect();
            const scaleMatch = /比例 ([0-9.]+) px\\/mm/.exec(
              byId('designStatus').textContent);
            const pxPerMm = Number(scaleMatch && scaleMatch[1]);
            const centerX = canvasRect.left + canvas.clientWidth / 2;
            const centerY = canvasRect.top + canvas.clientHeight / 2;
            const pointerEvent = (type, x, y, buttons) => new PointerEvent(type, {
              bubbles: true, pointerId: 7, pointerType: 'mouse',
              button: 0, buttons,
              clientX: centerX + x * pxPerMm,
              clientY: centerY + y * pxPerMm,
            });
            canvas.dispatchEvent(pointerEvent('pointerdown', 23.5, 0, 1));
            canvas.dispatchEvent(pointerEvent('pointermove', 25, 0, 1));
            canvas.dispatchEvent(pointerEvent('pointerup', 25, 0, 0));
            await wait(60);
            const draggedOuter = window.ValveDesign.getDraft().sketch.shapes
              .find((s) => s.role === 'piston_outer');
            byId('designUndo').click();
            const undoneOuter = window.ValveDesign.getDraft().sketch.shapes
              .find((s) => s.role === 'piston_outer');
            const dragWorks = Math.abs(draggedOuter.r - 25) < 1e-9
              && Math.abs(undoneOuter.r - 23.5) < 1e-9;
            byId('designTabDrawing').click();
            await wait(80);
            const changedDwg = window.ValveDrawing.build(Object.assign(
              {}, window.__shimtunerDesign.input(), {
                layers: window.__shimtunerProject.payload().case.input.layers || [],
                t_piston_mm: Number(byId('designTP').value),
                bypass_r_mm: Number(byId('designBypassR').value),
                ...window.ValveDesign.getDraft().piston,
              }));
            byId('designTabSketch').click();
            // 工程图导出链路（SVG/PNG 纯前端生成）
            const dwg = window.ValveDesign.buildCurrentDrawing();
            const svg = window.ValveDrawing.toSVG(dwg);
            const png = window.ValveDrawing.toPNG(dwg, 8);
            const exportOk = svg.startsWith('<svg')
              && svg.includes('VALVE BODY')
              && png.startsWith('data:image/png') && png.length > 5000;
            const rects = ['#designOverlay', '.design-body', '.design-canvas-wrap',
                           '#designCanvas', '.design-side'].map((sel) => {
              const el = document.querySelector(sel);
              const r = el.getBoundingClientRect();
              return [sel, Math.round(r.width), Math.round(r.height)];
            });
            // 显式应用：只改输入并标记旧结果过期，不自动计算。
            const applyStay = byId('designApplyStay');
            const enabled = !applyStay.disabled;
            applyStay.click();
            await wait(80);
            const stayedOpen = !overlay.classList.contains('hidden');
            const staleVisible = !byId('staleNotice').classList.contains('hidden');
            const projectDesign = window.__shimtunerProject.payload().case.design;
            const apply = byId('designApply');
            apply.click();
            await wait(80);
            // 主输入在设计页外发生变化时，重开草稿不能误报“已应用”。
            byId('pD').value = '48';
            btn.click();
            await wait(80);
            const driftBadge = byId('designDraftBadge');
            const driftVisible = driftBadge.classList.contains('drift')
              && driftBadge.textContent.includes('不同');
            const driftStatus = {
              className: driftBadge.className,
              text: driftBadge.textContent,
              mainDiameter: Number(byId('pD').value),
              draftDiameter: window.ValveDesign.getDraft().piston?.d_piston_mm,
            };
            byId('designClose').click();
            byId('pD').value = '47';
            await wait(40);
            const finalState = window.__shimtunerState();
            return {
              ok: visible && enabled && overlay.classList.contains('hidden')
                  && Number(byId('pD').value) === 47
                  && Number(byId('pN').value) === 6
                  && rows.length >= 9 && drawingTab && drawingPanel
                  && clearedDisabled && undoneRows >= 9 && undoneEnabled
                  && fromRows >= 9 && fromEnabled && exportOk
                  && noAutoRun && Math.abs(editedOuter.r - 23.5) < 1e-9
                  && reopenedValue === 47 && Math.abs(reopenedOuter.r - 23.5) < 1e-9
                  && dragWorks && driftVisible
                  && changedDwg.p.dPiston === 47 && stayedOpen && staleVisible
                  && projectDesign && projectDesign.sketch.shapes.length >= 5
                  && finalState.elapsedMs === initial.elapsedMs && !finalState.running,
              visible, enabled, closed: overlay.classList.contains('hidden'),
              drawingTab, drawingPanel, clearedRows, clearedDisabled,
              undoneRows, undoneEnabled, fromRows, fromEnabled, exportOk,
              noAutoRun, reopenedValue, changedDwgDiameter: changedDwg.p.dPiston,
              dragWorks, driftVisible, driftStatus, stayedOpen, staleVisible,
              projectDesignShapes: projectDesign?.sketch?.shapes?.length || 0,
              pD: Number(byId('pD').value), pN: Number(byId('pN').value),
              rows, rects,
            };
          })()`);
        } catch (err) {
          design = { ok: false, error: String(err) };
        }
      }
      // 可选：设计模式截图（人工检查布局）
      if (SMOKE_DESIGN && process.env.DESIGN_SHOT) {
        try {
          win.show();
          await win.webContents.executeJavaScript(
            `document.getElementById('designBtn').click();
             document.getElementById('designFromCurrent').click();
             document.getElementById('designTabSketch').click(); true`);
          await new Promise((r) => setTimeout(r, 700));
          if (process.env.DESIGN_SHOT_SKETCH) {
            const imgS = await win.webContents.capturePage();
            require('fs').writeFileSync(process.env.DESIGN_SHOT_SKETCH, imgS.toPNG());
          }
          await win.webContents.executeJavaScript(
            `document.getElementById('designTabDrawing').click(); true`);
          await new Promise((r) => setTimeout(r, 900));
          const img = await win.webContents.capturePage();
          require('fs').writeFileSync(process.env.DESIGN_SHOT, img.toPNG());
        } catch (err) {
          console.error('screenshot failed', err);
        }
      }
      let project = null;
      if (SMOKE_PROJECT && result && result.ready && !result.error) {
        try {
          project = await win.webContents.executeJavaScript(`(() => {
            const api = window.__shimtunerProject;
            if (!api) return { ok: false, error: 'project api missing' };
            const ar = document.getElementById('autoRun');
            if (ar) {
              ar.checked = false;
              ar.dispatchEvent(new Event('input', { bubbles: true }));
            }
            const base = api.payload();
            const synthetic = {
              schema: 'shimtuner-shock-project/1',
              project: {
                name: 'SMOKE-PROJ', vehicle: 'V-001', position: 'rear',
                valve_type: 'base', notes: 'smoke',
                reserved: { dyno_run_id: 'RUN-1', extra_num: 7 },
                custom_top: { keep: true },
              },
              schemes: {
                shim_stacks: [
                  { id: 's1', name: 'A',
                    layers: [{ d_in_mm: 18, d_out_mm: 42, t_mm: 0.25 }] },
                  { id: 's2', name: 'B',
                    layers: [
                      { d_in_mm: 18, d_out_mm: 36, t_mm: 0.20 },
                      { d_in_mm: 18, d_out_mm: 30, t_mm: 0.18 }] },
                ],
                restrictors: [
                  { id: 'r1', name: 'R',
                    piston: { n_ports: 3, port_width_mm: 13,
                      port_radial_mm: 6, port_radius_mm: 15,
                      bypass_d_mm: 2, bypass_n: 1, bypass_Cd: 0.62 } },
                  { id: 'r2', name: 'R2',
                    piston: { n_ports: 6, port_width_mm: 8,
                      port_radial_mm: 4, port_radius_mm: 16,
                      bypass_d_mm: 0, bypass_n: 0, bypass_Cd: 0.62 } },
                ],
              },
              active_schemes: { shim_stack: 's1', restrictor: 'r1' },
              case: {
                schema: 'shimtuner-flow-case/1', mode: 'rod',
                valve_type: 'base',
                design: {
                  version: 1,
                  dirty: true,
                  piston: {
                    d_piston_mm: 45, d_rod_mm: 20, n_ports: 6,
                    clamp_diameter_mm: 18, shim_outer_diameter_mm: 38,
                    port_radius_mm: 16, port_width_mm: 8,
                    port_radial_mm: 4, deck_height_mm: 0.01,
                    bypass_d_mm: 0, bypass_n: 0,
                  },
                  sketch: {
                    nextId: 3,
                    shapes: [
                      { id: 1, kind: 'circle', cx: 0, cy: 0, r: 22.5,
                        role: 'piston_outer' },
                      { id: 2, kind: 'circle', cx: 0, cy: 0, r: 10,
                        role: 'rod' },
                    ],
                  },
                  drawing: { t_piston_mm: 12, bypass_r_mm: 12.5 },
                },
                input: {
                  piston: { d_piston_mm: 45, d_rod_mm: 20, n_ports: 6,
                    port_width_mm: 8, port_radial_mm: 4,
                    port_radius_mm: 16, clamp_diameter_mm: 18,
                    deck_height_mm: 0.01, shim_outer_diameter_mm: 38,
                    bypass_d_mm: 0, bypass_n: 0, bypass_Cd: 0.62 },
                  fluid: { rho: 850, cSt: 15, p_back_MPa: 0,
                    p_vapor_kPa: 2, T_C: 25, KV40: 46, KV100: 8.6, VI: 180 },
                  coefficients: { C_d: 0.7, C_f: 0.3 },
                  layers: [{ d_in_mm: 18, d_out_mm: 42, t_mm: 0.25 }],
                  curve: { alpha: 0.5, tol_um: 2, max_iter: 25, nl: false,
                    n_radial: 12, n_theta: 12, window_load: false,
                    v_min_mps: 0.05, v_max_mps: 0.1, n_points: 2 },
                },
              },
            };
            api.apply(synthetic, '/tmp/smoke-project.json');
            const after = api.payload();
            const meta = api.meta();
            const sw = (id, val) => {
              const el = document.getElementById(id);
              el.value = val;
              el.dispatchEvent(new Event('change', { bubbles: true }));
            };
            sw('projStackList', 's2');
            sw('projRestrictList', 'r2');
            const switched = api.payload();
            const checks = {
              baseSchema: base.schema === 'shimtuner-shock-project/1',
              baseStacks: base.schemes.shim_stacks.length >= 1,
              baseRestrict: base.schemes.restrictors.length >= 1,
              name: meta.name === 'SMOKE-PROJ',
              vehicle: meta.vehicle === 'V-001',
              position: meta.position === 'rear',
              valve: meta.valve_type === 'base',
              rodBase: document.querySelector(
                'input[name="rodValve"]:checked')?.value === 'base',
              reservedRead: after.project.reserved?.dyno_run_id === 'RUN-1',
              extraRead: after.project.custom_top?.keep === true,
              restrictorRead: after.schemes.restrictors[0].piston.port_width_mm === 13,
              schemeLayers: after.schemes.shim_stacks[0].layers[0].d_out_mm === 42,
              stackSwitch: switched.case.input.layers[0].d_out_mm === 36,
              restrictorSwitch: switched.case.input.piston.n_ports === 6,
              designRoundTrip: after.case.design?.piston?.d_piston_mm === 45
                && after.case.design?.sketch?.shapes?.length === 2
                && after.case.design?.dirty === true,
              savedBadge: (document.getElementById('projectBadge') || {}).textContent
                === 'smoke-project.json',
            };
            return { ok: Object.values(checks).every(Boolean), checks };
          })()`);
        } catch (err) {
          project = { ok: false, error: String(err) };
        }
      }
      let modelLab = null;
      if (SMOKE_MODELS && result && result.ready && !result.error) {
        try {
          modelLab = await win.webContents.executeJavaScript(`(async () => {
            document.getElementById('modelLabBtn').click();
            await new Promise((r) => setTimeout(r, 1200));
            const loadOptions = document.querySelectorAll('#labLoad option').length;
            const presets = document.querySelectorAll('.lab-preset').length;
            const variants = document.querySelectorAll('.lab-variant').length;
            const visible = !document.getElementById('modelLabOverlay')
              .classList.contains('hidden');
            document.getElementById('labRun').click();
            let status = '';
            for (let i = 0; i < 60; i += 1) {
              await new Promise((r) => setTimeout(r, 200));
              status = document.getElementById('labStatus').textContent || '';
              if (status.startsWith('完成')) break;
            }
            const rows = document.querySelectorAll('#labTableBody tr').length;
            const firstF = document.querySelector('#labTableBody tr td:nth-child(3)');
            return { ok: visible && loadOptions >= 4 && presets >= 3 && variants >= 1
              && rows >= variants && status.startsWith('完成') && firstF
              && Number.isFinite(Number(firstF.textContent)),
            visible, loadOptions, presets, variants, rows, status };
          })()`);
          if (process.env.MODEL_LAB_SHOT) {
            win.show();
            await new Promise((r) => setTimeout(r, 500));
            const image = await win.webContents.capturePage();
            require('fs').writeFileSync(process.env.MODEL_LAB_SHOT, image.toPNG());
          }
        } catch (err) {
          modelLab = { ok: false, error: String(err) };
        }
      }
      const ok = Boolean(result && result.ready && !result.error
        && (!smokeMode || result.solver === smokeMode)
        && (!SMOKE_OPTIMIZE || (optimize && optimize.ok))
        && (!SMOKE_DESIGN || (design && design.ok))
        && (!SMOKE_PROJECT || (project && project.ok))
        && (!SMOKE_MODELS || (modelLab && modelLab.ok)));
      console.log(JSON.stringify({
        ok,
        mode: smokeMode || 'single',
        backend: state.url,
        python: state.python,
        renderer: result,
        design,
        project,
        optimize,
        modelLab,
      }, null, 2));
      stopBackend();
      app.exit(ok ? 0 : 1);
    });
    return;
  }

  createWindow();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

app.on('before-quit', () => { quitting = true; });
app.on('will-quit', stopBackend);
