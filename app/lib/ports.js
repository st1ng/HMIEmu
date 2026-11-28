'use strict';
// Datagram formats and JSON-line parsing, exactly as in docs/INTERFACE.md.
// Used by the main process and by the tests. No Electron dependency.

const EXT_FLAG = 0x80000000;

function toBytes(data) {
  if (data == null) return [];
  if (typeof data === 'string') {
    const h = data.replace(/[\s:,-]/g, '').replace(/^0x/i, '');
    if (h.length % 2 || /[^0-9a-f]/i.test(h)) throw new Error('bad hex data');
    const out = [];
    for (let i = 0; i < h.length; i += 2) out.push(parseInt(h.slice(i, i + 2), 16));
    return out;
  }
  return Array.from(data);
}

function parseCanId(id) {
  if (typeof id === 'number') return id >>> 0;
  const s = String(id).trim().replace(/^0x/i, '');
  if (!/^[0-9a-f]{1,8}$/i.test(s)) throw new Error('bad CAN id');
  return parseInt(s, 16) >>> 0;
}

// can_frame: id u32 LE (bit 31 = extended), len u8, 3 pad, 8 data bytes.
function encodeCan(id, data, extended) {
  let n = parseCanId(id);
  const bytes = toBytes(data);
  if (bytes.length > 8) throw new Error('CAN data longer than 8 bytes');
  if (bytes.some((b) => !(b >= 0 && b <= 255))) throw new Error('bad data byte');
  const ext = extended === undefined ? (n & 0x7fffffff) > 0x7ff : !!extended;
  n = (n & 0x1fffffff) >>> 0;
  if (!ext && n > 0x7ff) throw new Error('id too large for a standard frame');
  const buf = Buffer.alloc(16);
  buf.writeUInt32LE(((ext ? EXT_FLAG : 0) | n) >>> 0, 0);
  buf[4] = bytes.length;
  Buffer.from(bytes).copy(buf, 8);
  return buf;
}

function decodeCan(buf) {
  if (buf.length !== 16) throw new Error('CAN datagram must be 16 bytes');
  const raw = buf.readUInt32LE(0);
  const len = buf[4];
  if (len > 8) throw new Error('bad CAN length');
  const extended = (raw & EXT_FLAG) !== 0;
  return {
    id: (raw & 0x1fffffff) >>> 0,
    extended,
    data: Array.from(buf.subarray(8, 8 + len)),
  };
}

function hex(bytes) {
  return bytes.map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
}

// MOST control message, big endian:
// device u16, function block u8, instance u8, function id u16, op type u8, length u16, data.
function encodeMost(m) {
  const data = Buffer.from(toBytes(m.data));
  const buf = Buffer.alloc(9 + data.length);
  buf.writeUInt16BE(m.device & 0xffff, 0);
  buf[2] = m.fblock & 0xff;
  buf[3] = m.inst & 0xff;
  buf.writeUInt16BE(m.func & 0xffff, 4);
  buf[6] = m.op & 0xff;
  buf.writeUInt16BE(data.length, 7);
  data.copy(buf, 9);
  return buf;
}

function decodeMost(buf) {
  if (buf.length < 9) throw new Error('MOST datagram too short');
  const len = buf.readUInt16BE(7);
  if (buf.length < 9 + len) throw new Error('MOST datagram truncated');
  return {
    device: buf.readUInt16BE(0),
    fblock: buf[2],
    inst: buf[3],
    func: buf.readUInt16BE(4),
    op: buf[6],
    data: Array.from(buf.subarray(9, 9 + len)),
  };
}

function encodePower(on) {
  return Buffer.from(on ? 'on' : 'off', 'ascii');
}

// Incremental parser for the core's standard output. Lines that are not JSON
// objects are returned as {event:'raw', text} so nothing is lost.
class JsonLineParser {
  constructor() { this.rest = ''; }
  push(chunk) {
    this.rest += typeof chunk === 'string' ? chunk : chunk.toString('utf8');
    const out = [];
    let i;
    while ((i = this.rest.indexOf('\n')) >= 0) {
      const line = this.rest.slice(0, i).replace(/\r$/, '');
      this.rest = this.rest.slice(i + 1);
      const ev = parseLine(line);
      if (ev) out.push(ev);
    }
    return out;
  }
  end() {
    const ev = parseLine(this.rest);
    this.rest = '';
    return ev ? [ev] : [];
  }
}

function parseLine(line) {
  if (!line.trim()) return null;
  try {
    const v = JSON.parse(line);
    if (v && typeof v === 'object' && !Array.isArray(v)) return v;
  } catch (_) { /* fall through */ }
  return { event: 'raw', text: line };
}

// Split a command line such as: python3 -m hmiemu  /  node "/a b/mock.js"
function splitCommandLine(s) {
  const out = [];
  let cur = '';
  let q = null;
  let has = false;
  for (const ch of s) {
    if (q) {
      if (ch === q) q = null; else cur += ch;
    } else if (ch === '"' || ch === "'") { q = ch; has = true; }
    else if (/\s/.test(ch)) { if (has || cur) out.push(cur); cur = ''; has = false; }
    else { cur += ch; has = true; }
  }
  if (q) throw new Error('unbalanced quote in command line');
  if (has || cur) out.push(cur);
  return out;
}

module.exports = {
  encodeCan, decodeCan, encodeMost, decodeMost, encodePower,
  JsonLineParser, splitCommandLine, toBytes, parseCanId, hex,
};
