'use strict';
const { app, BrowserWindow, dialog, ipcMain } = require('electron');
const { spawn } = require('node:child_process');
const dgram = require('node:dgram');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const P = require('./lib/ports');
const C = require('./lib/controls');
const { CyclicSenders } = require('./lib/cyclic');
const { RawReader } = require('./lib/raw');

const REPO_ROOT = path.resolve(__dirname, '..');
const COMMANDS = new Set(['scan', 'doctor', 'install', 'setup', 'run', 'controls', 'probe']);
const KILL_AFTER_MS = 5000;

let win = null;
let job = null;      // { id, child, command, killTimer }
let jobSeq = 0;
let ports = null;    // announced by `run`
let sockets = {};    // key -> dgram socket ('power', 'most', 'can:<bus>')
const quick = new Set(); // short core commands and probes, outside the one job slot
const probes = new Map(); // probe id -> child process
const controlsCache = new Map(); // family -> controls description (from `controls`)
// the pictures of `run --raw-pictures`: the newest one of each display goes to the page, which draws it with WebGL
const rawReader = new RawReader((f) => fs.promises.readFile(f), (frame) => send('core:raw', frame));
const cyc = new CyclicSenders({
  send: (f) => canSend(f.bus, f.id, f.data, f.extended),
  onChange: (list) => send('cyclic:changed', list),
  onError: (key, err) => send('cyclic:error', { key, error: err.message }),
});

// ---- settings -------------------------------------------------------------
function settingsFile() { return path.join(app.getPath('userData'), 'settings.json'); }
function readSettings() {
  try { return JSON.parse(fs.readFileSync(settingsFile(), 'utf8')); } catch (_) { return {}; }
}
function writeSettings(s) {
  try {
    fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
    fs.writeFileSync(settingsFile(), JSON.stringify(s, null, 2));
  } catch (e) { console.error('settings not saved:', e.message); }
}

// ---- renderer messages ----------------------------------------------------
function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

// ---- core process ---------------------------------------------------------
function coreCommandLine() {
  const env = process.env.HMIEMU_CORE;
  return env && env.trim() ? P.splitCommandLine(env) : ['python3', '-m', 'hmiemu'];
}

function validArg(s) { return typeof s === 'string' && s.length > 0 && s.length < 4096 && !s.includes('\0'); }

function buildArgs(command, args) {
  if (!COMMANDS.has(command)) throw new Error('unknown command');
  if (!Array.isArray(args) || !args.every(validArg)) throw new Error('bad arguments');
  return [command, ...args, '--json'];
}

function startJob(command, args) {
  if (job) throw new Error('another command is still running');
  const full = buildArgs(command, args);
  const [exe, ...pre] = coreCommandLine();
  const id = ++jobSeq;
  const parser = new P.JsonLineParser();
  let child;
  try {
    child = spawn(exe, [...pre, ...full], { cwd: REPO_ROOT, stdio: ['pipe', 'pipe', 'pipe'], env: process.env });
  } catch (e) {
    throw new Error(`cannot start the core: ${e.message}`);
  }
  job = { id, child, command, killTimer: null };
  console.log(`[core ${id}] ${exe} ${[...pre, ...full].join(' ')}`);

  const handle = (ev) => {
    if (ev.event === 'ports') openPorts(ev);
    if (ev.event === 'can') send('core:can', ev);
    if (ev.event === 'frame' && typeof ev.path === 'string') ev.url = pathToFileURL(ev.path).href;
    if (ev.event === 'frame' && typeof ev.raw === 'string') rawReader.push(ev);
    send('core:event', { job: id, ...ev });
  };
  child.stdout.on('data', (d) => parser.push(d).forEach(handle));
  child.stdout.on('end', () => parser.end().forEach(handle));
  let errTail = '';
  child.stderr.on('data', (d) => {
    const t = d.toString('utf8');
    errTail = (errTail + t).slice(-4000);
    t.split('\n').filter(Boolean).forEach((line) => send('core:event', { job: id, event: 'stderr', text: line }));
  });
  child.on('error', (e) => {
    send('core:event', { job: id, event: 'stderr', text: `cannot run the core: ${e.message}` });
    errTail = e.message;
  });
  child.on('close', (code, signal) => {
    if (job && job.id === id) {
      clearTimeout(job.killTimer);
      job = null;
    }
    if (command === 'run') closePorts();
    console.log(`[core ${id}] exit code=${code} signal=${signal}`);
    send('core:exit', { job: id, code, signal, error: code === 0 ? null : (errTail.trim().split('\n').pop() || null) });
  });
  return id;
}

// A core command that is not the job: a controls read or a probe. Its events go to onEvent; resolves on exit.
function spawnCore(command, args, onEvent) {
  const full = buildArgs(command, args);
  const [exe, ...pre] = coreCommandLine();
  const parser = new P.JsonLineParser();
  const child = spawn(exe, [...pre, ...full], { cwd: REPO_ROOT, stdio: ['pipe', 'pipe', 'pipe'], env: process.env });
  quick.add(child);
  let errTail = '';
  const handle = (ev) => onEvent(ev);
  child.stdout.on('data', (d) => parser.push(d).forEach(handle));
  child.stdout.on('end', () => parser.end().forEach(handle));
  child.stderr.on('data', (d) => { errTail = (errTail + d.toString('utf8')).slice(-4000); });
  child.on('error', (e) => { errTail = e.message; });
  const exited = new Promise((resolve) => {
    child.on('close', (code, signal) => {
      quick.delete(child);
      resolve({ code, signal, error: code === 0 ? null : (errTail.trim().split('\n').pop() || null) });
    });
  });
  return { child, exited };
}

async function loadControls(family) {
  if (typeof family !== 'string' || !/^[a-z0-9-]{1,40}$/.test(family)) throw new Error('bad family');
  if (controlsCache.has(family)) return controlsCache.get(family);
  const events = [];
  const { exited } = spawnCore('controls', [family], (ev) => events.push(ev));
  const x = await exited;
  const bad = events.find((ev) => ev.event === 'done' && ev.ok === false);
  if (bad) throw new Error(bad.error || 'no controls');
  const c = events.find((ev) => ev.family && !ev.event);
  if (!c || x.code !== 0) throw new Error(x.error || 'the core gave no controls description');
  controlsCache.set(family, c);
  return c;
}

function stopProbes() {
  for (const c of probes.values()) { try { c.kill('SIGTERM'); } catch (_) { /* gone */ } }
}

function stopJob() {
  if (!job) return false;
  const j = job;
  cyc.stopAll();
  stopProbes();
  if (j.killTimer) return true;
  try { j.child.stdin.end(); } catch (_) { /* ignore */ }
  j.child.kill('SIGTERM');
  j.killTimer = setTimeout(() => { try { j.child.kill('SIGKILL'); } catch (_) { /* gone */ } }, KILL_AFTER_MS);
  return true;
}

// ---- UDP ports ------------------------------------------------------------
// One socket per port, bound to an ephemeral local port, so replies the core
// sends "to the sender of the last datagram" come back to us.
function openSocket(key, cb) {
  const s = dgram.createSocket('udp4');
  s.on('error', (e) => console.error(`[udp ${key}]`, e.message));
  s.on('message', (msg) => { if (cb) cb(msg); });
  s.bind(0, '127.0.0.1');
  sockets[key] = s;
}

function openPorts(ev) {
  closePorts();
  ports = {
    power: ev.power || null,
    can: Array.isArray(ev.can) ? ev.can : [],
    most: ev.most || null,
    someip: ev.someip || null,
    video: ev.video || null,
  };
  if (ports.power) openSocket('power');
  if (ports.most) openSocket('most');
  ports.can.forEach((c) => openSocket('can:' + c.bus));
  send('ports:changed', ports);
}

function closePorts() {
  cyc.stopAll();
  stopProbes();
  for (const s of Object.values(sockets)) { try { s.close(); } catch (_) { /* closed */ } }
  sockets = {};
  if (ports) { ports = null; send('ports:changed', null); }
}

function sendDatagram(key, port, buf) {
  const s = sockets[key];
  if (!s) throw new Error('port is not open');
  s.send(buf, port, '127.0.0.1', (e) => { if (e) console.error(`[udp ${key}]`, e.message); });
}

function wrap(fn) {
  return async (_e, ...a) => {
    try { return { ok: true, value: await fn(...a) }; } catch (e) { return { ok: false, error: e.message }; }
  };
}

ipcMain.handle('settings:get', wrap(() => readSettings()));
ipcMain.handle('settings:set', wrap((patch) => {
  const s = { ...readSettings() };
  for (const k of ['psdz', 'family', 'variant']) if (k in patch && (patch[k] === null || typeof patch[k] === 'string')) s[k] = patch[k];
  writeSettings(s);
  return s;
}));
ipcMain.handle('dialog:folder', wrap(async (start) => {
  const r = await dialog.showOpenDialog(win, {
    title: 'Choose the PSdZ data folder',
    properties: ['openDirectory'],
    defaultPath: typeof start === 'string' && start ? start : undefined,
  });
  return r.canceled ? null : r.filePaths[0];
}));
ipcMain.handle('core:start', wrap((command, args) => startJob(command, args)));
ipcMain.handle('core:stop', wrap(() => stopJob()));
ipcMain.handle('ports:get', wrap(() => ports));
ipcMain.handle('ports:power', wrap((on) => {
  if (!ports || !ports.power) throw new Error('no power port');
  if (!on) { cyc.stopAll(); stopProbes(); } // supply off: the senders stop first, nothing keeps feeding the unit
  sendDatagram('power', ports.power.port, P.encodePower(!!on));
}));
// The one way frames go to the unit's CAN port: used by the raw form and by the cyclic senders.
function canSend(bus, id, data, extended) {
  if (!ports || !ports.can.length) throw new Error('no CAN port');
  const c = bus ? ports.can.find((x) => x.bus === bus) : ports.can[0];
  if (!c) throw new Error(`no CAN bus "${bus}"`);
  sendDatagram('can:' + c.bus, c.port, P.encodeCan(id, data, extended));
}
ipcMain.handle('ports:can', wrap((bus, id, data, extended) => canSend(bus, id, data, extended)));
ipcMain.handle('ports:most', wrap((m) => {
  if (!ports || !ports.most) throw new Error('no MOST port');
  sendDatagram('most', ports.most.port, P.encodeMost(m || {}));
}));

// ---- controls, cyclic senders, raw periodic frames, probes ----------------
const SIGNAL_KINDS = new Set(['enum', 'number']);
function activeArgs() {
  const a = {};
  for (const e of cyc.entries()) if (e.kind === 'signal') a[e.meta.signal] = e.meta.arg;
  return a;
}
// Stop the signals whose requirements are no longer met (speed needs ignition on, for example).
function dropUnmet(ctl) {
  for (const e of cyc.entries()) {
    if (e.kind !== 'signal') continue;
    if (C.missingRequirements(ctl, e.meta.signal, activeArgs()).length) cyc.stop(e.key);
  }
}

ipcMain.handle('controls:get', wrap((family) => loadControls(family)));

ipcMain.handle('cyclic:set', wrap(async (req) => {
  if (!req || typeof req !== 'object') throw new Error('bad request');
  const ctl = await loadControls(req.family);
  const signal = (ctl.signals || []).find((x) => x.name === req.signal);
  if (!signal || !SIGNAL_KINDS.has(signal.kind)) throw new Error(`no signal ${req.signal}`);
  const missing = C.missingRequirements(ctl, req.signal, activeArgs());
  if (missing.length) throw new Error(`${req.signal} needs ${missing.join(', ')}`);
  const plan = C.plan(ctl, req.signal, req.arg);
  const key = 'signal:' + req.signal;
  if (!plan.length) {
    cyc.stop(key);
  } else if (cyc.has(key) && cyc.entries().find((e) => e.key === key).kind === 'signal' && signal.kind === 'number') {
    plan.forEach((p) => cyc.setValues(key, p.message, p.values));
    cyc.entries().find((e) => e.key === key).meta.arg = req.arg;
    cyc.onChange(cyc.list());
  } else {
    cyc.start(key, {
      kind: 'signal', label: signal.label || req.signal,
      meta: { signal: req.signal, arg: req.arg, family: req.family },
      items: plan.map((p) => ({ name: p.message, sender: new C.FrameSender(ctl, p.message, p.values), period_ms: p.period_ms })),
    });
  }
  dropUnmet(ctl);
  return true;
}));

ipcMain.handle('cyclic:stop', wrap((key) => {
  if (key == null) { cyc.stopAll(); return true; }
  if (typeof key !== 'string') throw new Error('bad key');
  return cyc.stop(key);
}));

ipcMain.handle('cyclic:list', wrap(() => cyc.list()));

function rawKey(bus, id) { return `raw:${bus || ''}:${String(id).toUpperCase()}`; }
ipcMain.handle('raw:send', wrap((req) => {
  if (!req || typeof req !== 'object') throw new Error('bad request');
  const period = Number(req.period_ms) || 0;
  if (!(period === 0 || (period >= 5 && period <= 60000))) throw new Error('period must be 5 to 60000 ms, or empty');
  const frame = P.encodeCan(req.id, req.data, req.extended); // validates id and data before anything starts
  const bus = req.bus || null;
  if (!period) { canSend(bus, req.id, req.data, req.extended); return true; }
  const parsed = P.decodeCan(frame);
  const hexData = P.hex(parsed.data);
  const sender = { next: () => ({ bus, id: parsed.id.toString(16).toUpperCase(), extended: parsed.extended, data: parsed.data }) };
  cyc.start(rawKey(bus, parsed.id.toString(16)), {
    kind: 'raw', label: `CAN ${bus || 'first bus'} ${parsed.id.toString(16).toUpperCase()} ${hexData || '-'} every ${period} ms`,
    meta: { bus, id: parsed.id.toString(16).toUpperCase(), data: hexData, period_ms: period },
    items: [{ name: 'raw', sender, period_ms: period }],
  });
  return true;
}));
ipcMain.handle('raw:stop', wrap((req) => {
  if (!req || typeof req !== 'object') throw new Error('bad request');
  return cyc.stop(rawKey(req.bus || null, P.parseCanId(req.id).toString(16)));
}));

ipcMain.handle('probe:run', wrap((family, args) => {
  if (!Array.isArray(args) || !args.every(validArg)) throw new Error('bad arguments');
  if (typeof family !== 'string' || !/^[a-z0-9-]{1,40}$/.test(family)) throw new Error('bad family');
  const id = ++jobSeq;
  const { child, exited } = spawnCore('probe', [family, ...args], (ev) => send('probe:event', { probe: id, ...ev }));
  probes.set(id, child);
  exited.then((x) => { probes.delete(id); send('probe:exit', { probe: id, ...x }); });
  return id;
}));
ipcMain.handle('probe:stop', wrap((id) => {
  const child = probes.get(id);
  if (!child) return false;
  child.kill('SIGTERM');
  return true;
}));

// ---- window & lifecycle ---------------------------------------------------
function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 820, minWidth: 900, minHeight: 600,
    backgroundColor: '#14161a',
    title: 'HMIEmu',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.webContents.on('will-navigate', (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.webContents.on('console-message', (_e, level, msg) => { if (level >= 2) console.error('[renderer]', msg); });
  win.on('closed', () => { cyc.stopAll(); stopProbes(); win = null; });
}

let quitting = false;
app.on('before-quit', (e) => {
  cyc.stopAll();
  stopProbes();
  for (const c of quick) { try { c.kill('SIGTERM'); } catch (_) { /* gone */ } }
  if (quitting || !job) return;
  e.preventDefault();
  quitting = true;
  const j = job;
  j.child.once('close', () => app.quit());
  stopJob();
  setTimeout(() => app.quit(), KILL_AFTER_MS + 500);
});
app.on('window-all-closed', () => app.quit());
app.whenReady().then(() => {
  console.log('HMIEmu app ready; core =', process.env.HMIEMU_CORE || 'python3 -m hmiemu', '; cwd =', REPO_ROOT);
  createWindow();
});
process.on('uncaughtException', (e) => console.error('uncaught:', e));
