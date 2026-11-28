#!/usr/bin/env node
'use strict';
// Stand-in for `python -m hmiemu <command> --json`, with invented data.
// CAN id 1A1: bytes 0-1 little endian = speed in 0.1 km/h; the number follows it.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const dgram = require('node:dgram');

const out = (o) => process.stdout.write(JSON.stringify(o) + '\n');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const WORK = process.env.HMIEMU_WORK || path.join(os.tmpdir(), 'hmiemu-mock');
const STATE = path.join(WORK, 'mock-state.json');

const FAMILIES = [
  { id: 'g30-high', name: 'Sample series high cluster', displays: ['cluster', 'hud'], ports: ['power', 'can', 'someip', 'video'], support: 'full',
    how: 'Both processors run the real firmware on two emulator boards, joined by their link. Invented sample data.',
    note: 'Works: cluster and head-up display. Missing: nothing in this sample.', variants: [
      { name: 'SAMPLE_HIGH_A', units: [{ kind: 'swfl', id: '0000a001', version: '1.2.3', file: 'data/a001.bin', present: true }, { kind: 'swfl', id: '0000a002', version: '1.2.0', file: 'data/a002.bin', present: true }] },
      { name: 'SAMPLE_HIGH_B', units: [{ kind: 'swfl', id: '0000a001', version: '1.3.0', file: 'data/a001b.bin', present: true }] }] },
  { id: 'mini-f5x-hud', name: 'Sample compact cluster with HUD', displays: ['cluster', 'hud'], ports: ['power', 'can', 'most'], support: 'partial',
    how: 'Both processors run the real firmware; the compact family. Invented sample data.',
    note: 'Works: pictures. Missing: some warnings are not drawn yet.', variants: [
      { name: 'SAMPLE_COMPACT', units: [{ kind: 'swfl', id: '0000b001', version: '0.9.1', file: 'data/b001.bin', present: true }, { kind: 'swfl', id: '0000b002', version: '0.9.1', file: '', present: false }] }] },
  { id: 'g30-mid', name: 'Sample series mid cluster', displays: ['cluster'], ports: ['power', 'can'], support: 'full', how: 'Both processors run the real firmware. Invented sample data.', note: 'Works: the cluster display. Missing: nothing in this sample.', variants: [
    { name: 'SAMPLE_MID', units: [{ kind: 'swfl', id: '0000c001', version: '2.0.0', file: 'data/c001.bin', present: true }] }] },
  { id: null, name: 'Unmatched cluster', displays: ['cluster'], ports: [], support: 'none', note: 'No family matches this unit.', variants: [
    { name: 'SAMPLE_UNKNOWN', units: [{ kind: 'swfl', id: '0000d001', version: '3.1.4', file: 'data/d001.bin', present: true }] }] },
];
const REQS = [
  { id: 'qemu', name: 'Emulator with the HMIEmu boards', why: 'runs the graphics processor', version: '9.0.0',
    install: { how: 'build', commands: ['./boards/qemu/build.sh'], size: 'about 300 MB', time: '10 min' } },
  { id: 'pylibs', name: 'Python libraries', why: 'unpack and draw', version: '1.0',
    install: { how: 'pip', commands: ['python3 -m pip install -r requirements.txt'], size: 'about 40 MB', time: '1 min' } },
  { id: 'toolchain', name: 'Image tools', why: 'build memory images at set-up', version: '2.4',
    install: { how: 'brew', commands: ['brew install sample-image-tools'], size: 'about 80 MB', time: '3 min' } },
];

// An invented controls description in the schema of docs/CONTROLS.md. Not the real family's data.
const MOCK_CONTROLS = {
  family: 'g30-high', schema: 1,
  buses: [{ name: 'k-can', port: 'can', bitrate: 500000, note: 'invented' }],
  checksums: { 'sample-crc8': { kind: 'crc8', polynomial: '0x2F', reflected: false, final_xor: '0xFF',
    description: 'Invented: register from 0 over the data identifier (low byte, then high), then bytes 1 to the last.' } },
  messages: [
    { name: 'sample_wake_3A0', label: 'Invented wake', bus: 'k-can', id: '3A0', length: 2, cycle_ms: 100, init: '0100' },
    { name: 'sample_state_2F0', label: 'Invented state', bus: 'k-can', id: '2F0', length: 8, cycle_ms: 100, init: '0000000000000000',
      fields: [{ name: 'state', start_bit: 48, length: 4, byte_order: 'little', factor: 1, offset: 0, min: 0, max: 15,
        values: { 2: 'invented ignition on', 0: 'invented off' } }],
      counter: { start_bit: 8, length: 4, min: 0, max: 14 },
      checksum: { algorithm: 'sample-crc8', byte: 0, data_id: '0x0055' },
      note: 'invented: the alive counter and the checksum are here so the code path runs' },
    { name: 'sample_speed_1B0', label: 'Invented speed', bus: 'k-can', id: '1B0', length: 4, cycle_ms: 20, init: '00000000',
      fields: [{ name: 'speed', start_bit: 16, length: 16, byte_order: 'little', factor: 0.1, offset: 0, unit: 'km/h', min: 0, max: 3000 }],
      counter: { start_bit: 8, length: 4, min: 0, max: 14 } },
    { name: 'sample_rpm_4C0', label: 'Invented engine', bus: 'k-can', id: '4C0', length: 8, cycle_ms: 50, init: '0000000000000000',
      fields: [{ name: 'rpm', start_bit: 16, length: 14, byte_order: 'little', factor: 4, offset: 0, unit: '1/min', min: 0, max: 8000 }] },
  ],
  signals: [
    { name: 'ignition', label: 'Ignition', kind: 'enum',
      states: {
        on: { send: [{ message: 'sample_wake_3A0' }, { message: 'sample_state_2F0', fields: { state: 2 } }] },
        off: { send: [] },
      }, verified: false },
    { name: 'speed', label: 'Speed', kind: 'number', unit: 'km/h', min: 0, max: 260, message: 'sample_speed_1B0', field: 'speed',
      requires: [{ signal: 'ignition', state: 'on' }], verified: true },
    { name: 'rpm', label: 'Engine speed', kind: 'number', unit: '1/min', min: 0, max: 7000, message: 'sample_rpm_4C0', field: 'rpm',
      requires: [{ signal: 'ignition', state: 'on' }], verified: false, note: 'invented: not seen in a picture' },
  ],
  not_available: {
    gear: 'invented: this mock has no selector message',
    guidance: 'invented: this mock does not offer route guidance',
  },
};

function args() {
  const a = process.argv.slice(2).filter((x) => x !== '--json');
  const opt = {}; const pos = [];
  for (let i = 1; i < a.length; i++) {
    if (a[i].startsWith('--')) opt[a[i].slice(2)] = a[++i]; else pos.push(a[i]);
  }
  return { cmd: a[0], pos, opt };
}
function readState() { try { return JSON.parse(fs.readFileSync(STATE, 'utf8')); } catch (_) { return { installed: [] }; } }
function writeState(s) { fs.mkdirSync(WORK, { recursive: true }); fs.writeFileSync(STATE, JSON.stringify(s)); }
function fail(msg) { out({ event: 'done', ok: false, error: msg }); process.stderr.write(msg + '\n'); process.exit(1); }

function scan(folder) {
  if (!folder) return fail('scan needs a folder');
  if (!fs.existsSync(folder)) return fail('folder does not exist: ' + folder);
  out({ event: 'scan', psdz: folder, families: FAMILIES });
}
function doctor(fam) {
  if (!FAMILIES.some((f) => f.id === fam)) return fail('unknown family: ' + fam);
  const have = new Set(readState().installed);
  const requirements = REQS.map((r) => (have.has(r.id) ? { ...r, present: true, install: null } : { ...r, present: false, version: null }));
  out({ event: 'doctor', family: fam, ok: requirements.every((r) => r.present), requirements });
}
async function steps(texts, onStep) {
  for (let i = 0; i < texts.length; i++) {
    out({ event: 'progress', step: i + 1, of: texts.length, text: texts[i] });
    for (let k = 1; k <= 3; k++) { out({ event: 'log', text: `${texts[i]} (${k}/3)` }); await sleep(250); }
    if (onStep) onStep(i);
  }
}
async function install(fam, opt) {
  if (!FAMILIES.some((f) => f.id === fam)) return fail('unknown family: ' + fam);
  const st = readState();
  const want = opt.only ? opt.only.split(',') : REQS.map((r) => r.id).filter((id) => !st.installed.includes(id));
  if (want.some((id) => !REQS.some((r) => r.id === id))) return fail('unknown requirement: ' + want.join(','));
  await steps(want.map((id) => 'Installing ' + id), (i) => { st.installed = [...new Set([...st.installed, want[i]])]; writeState(st); });
  out({ event: 'done', ok: true });
}
async function setup(fam, opt) {
  if (!FAMILIES.some((f) => f.id === fam)) return fail('unknown family: ' + fam);
  if (!opt.psdz) return fail('--psdz is required');
  await steps(['Reading the PSdZ folder', 'Unpacking units', 'Building memory images', 'Preparing coding'], null);
  out({ event: 'done', ok: true });
}

// ---- PNG drawing ----------------------------------------------------------
const FONT = { // 5x7 digits, invented bitmaps
  0: '01110 10001 10011 10101 11001 10001 01110', 1: '00100 01100 00100 00100 00100 00100 01110',
  2: '01110 10001 00001 00010 00100 01000 11111', 3: '11110 00001 00001 01110 00001 00001 11110',
  4: '00010 00110 01010 10010 11111 00010 00010', 5: '11111 10000 11110 00001 00001 10001 01110',
  6: '00110 01000 10000 11110 10001 10001 01110', 7: '11111 00001 00010 00100 01000 01000 01000',
  8: '01110 10001 10001 01110 10001 10001 01110', 9: '01110 10001 10001 01111 00001 00010 01100',
  '.': '00000 00000 00000 00000 00000 01100 01100', '-': '00000 00000 00000 11111 00000 00000 00000',
  ' ': '00000 00000 00000 00000 00000 00000 00000',
};
const CRC = new Uint32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
function crc32(buf) { let c = 0xffffffff; for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}
function png(w, h, rgb) {
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const raw = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++) rgb.copy(raw, y * (w * 3 + 1) + 1, y * w * 3, (y + 1) * w * 3);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
function canvas(w, h, bg) {
  const px = Buffer.alloc(w * h * 3);
  for (let i = 0; i < w * h; i++) { px[i * 3] = bg[0]; px[i * 3 + 1] = bg[1]; px[i * 3 + 2] = bg[2]; }
  return { w, h, px,
    rect(x, y, rw, rh, c) { for (let j = Math.max(0, y); j < Math.min(h, y + rh); j++) for (let i = Math.max(0, x); i < Math.min(w, x + rw); i++) { const o = (j * w + i) * 3; px[o] = c[0]; px[o + 1] = c[1]; px[o + 2] = c[2]; } },
    text(s, x, y, sc, c) { for (const ch of s) { const g = (FONT[ch] || FONT[' ']).split(' '); g.forEach((row, ry) => [...row].forEach((v, rx) => { if (v === '1') this.rect(x + rx * sc, y + ry * sc, sc, sc, c); })); x += 6 * sc; } },
  };
}
function writeAtomic(file, buf) { const t = file + '.tmp'; fs.writeFileSync(t, buf); fs.renameSync(t, file); }

// ---- run --------------------------------------------------------------------
async function run(fam) {
  if (!FAMILIES.some((f) => f.id === fam)) return fail('unknown family: ' + fam);
  const f = FAMILIES.find((x) => x.id === fam);
  const outDir = path.join(WORK, fam, 'out'); fs.mkdirSync(outDir, { recursive: true });
  let speed = 0; let power = true; let n = 0; let clientOf = {};
  const socks = [];
  const bind = (key, onMsg) => new Promise((res) => {
    const s = dgram.createSocket('udp4');
    s.on('message', (m, r) => onMsg(m, r, s));
    s.bind(0, '127.0.0.1', () => { socks.push(s); res(s.address().port); });
  });
  const ann = { event: 'ports' };
  ann.power = { kind: 'udp', port: await bind('power', (m) => { const t = m.toString().trim(); if (t === 'on' || t === 'off') { power = t === 'on'; out({ event: 'log', text: 'power ' + t }); out({ event: 'state', state: 'running', text: power ? 'running' : 'supply off' }); } }) };
  ann.can = [];
  for (const bus of ['k-can', 'f-can']) {
    const port = await bind(bus, (m, r, s) => {
      if (m.length !== 16) { out({ event: 'log', text: `bad CAN datagram (${m.length} bytes)` }); return; }
      const raw = m.readUInt32LE(0); const len = m[4];
      const id = (raw & 0x1fffffff).toString(16).toUpperCase(); const data = m.subarray(8, 8 + Math.min(len, 8));
      if (!(id === '1A1' && len >= 2) && !power) return;
      if (id === '1A1' && len >= 2) speed = data.readUInt16LE(0) / 10;
      clientOf[bus] = r;
      out({ event: 'can', bus, id, data: data.toString('hex').toUpperCase(), dir: 'tx' });
      s.send(m, r.port, r.address);
    });
    ann.can.push({ bus, kind: 'udp', port });
  }
  if (f.ports.includes('most')) ann.most = { kind: 'udp', port: await bind('most', (m) => out({ event: 'log', text: 'MOST message, ' + m.length + ' bytes' })) };
  if (f.ports.includes('someip')) ann.someip = { kind: 'ip', address: '127.0.0.1', sd_port: 30490, note: 'not served by the mock' };
  if (f.ports.includes('video')) ann.video = { kind: 'udp', port: await bind('video', () => {}) };
  out(ann);
  out({ event: 'state', state: 'booting', text: 'starting the boards' });

  let stopping = false;
  const stop = () => { if (stopping) return; stopping = true; out({ event: 'state', state: 'stopped', text: 'stopped' }); socks.forEach((s) => s.close()); clearInterval(timer); setTimeout(() => process.exit(0), 50); };
  process.on('SIGTERM', stop); process.on('SIGINT', stop);
  process.stdin.on('end', stop); process.stdin.resume();

  const draw = (name, w, h, tag) => {
    const c = canvas(w, h, power ? [12, 16, 24] : [0, 0, 0]);
    if (power) {
      const sc = Math.floor(h / 14);
      c.rect(0, h - sc, Math.round(w * Math.min(speed, 250) / 250), sc, [90, 162, 255]);
      c.text(speed.toFixed(1), Math.round(w * 0.08), Math.round(h * 0.2), sc, [230, 235, 240]);
      c.text(String(n % 100), w - 6 * sc * 2 - 8, 8, Math.max(2, sc / 3 | 0), [92, 201, 138]);
    }
    const file = path.join(outDir, name + '.png'); writeAtomic(file, png(w, h, c.px));
    out({ event: 'frame', display: name, n, width: w, height: h, path: file });
  };
  await sleep(3000);
  if (stopping) return;
  out({ event: 'state', state: 'running', text: 'running' });
  const timer = setInterval(() => {
    n++;
    draw('cluster', 960, 360);
    if (f.displays.includes('hud')) draw('hud', 480, 240);
  }, 500);
}

(async () => {
  const { cmd, pos, opt } = args();
  switch (cmd) {
    case 'scan': return scan(pos[0]);
    case 'doctor': return doctor(pos[0]);
    case 'install': return install(pos[0], opt);
    case 'setup': return setup(pos[0], opt);
    case 'controls':
      if (pos[0] !== 'g30-high') return fail('no controls for family ' + pos[0]);
      return out(MOCK_CONTROLS);
    case 'probe':
      if (pos[1] === 'guidance') return fail('guidance: not available for this family');
      return fail('the mock does not send probe frames');
    case 'run': return run(pos[0]);
    default: return fail('unknown command: ' + cmd);
  }
})();
