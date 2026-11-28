'use strict';
// Builds CAN frames from a family's controls description (docs/CONTROLS.md).
// Pure: no Electron, no I/O. Used by the main process (cyclic senders) and by the renderer (labels, limits).
// The encoding follows hmiemu/probe.py, which the tests check against.

function fail(msg) { throw new Error(msg); }

function parseHexNumber(s, what) {
  const h = String(s).trim();
  if (!/^0x[0-9a-f]+$/i.test(h) && !/^[0-9]+$/.test(h)) fail(`${what}: not a number: ${s}`);
  return Number(h);
}

// Hex text to bytes, padded with zeros up to `length`.
function bytesFromHex(hex, length) {
  const h = String(hex || '').replace(/\s/g, '');
  if (h.length % 2 || /[^0-9a-f]/i.test(h)) fail(`bad hex: ${hex}`);
  const out = [];
  for (let i = 0; i < h.length; i += 2) out.push(parseInt(h.slice(i, i + 2), 16));
  if (out.length > length) fail(`hex longer than ${length} bytes: ${hex}`);
  while (out.length < length) out.push(0);
  return out;
}

// Round half to even, as Python's round() does.
function roundHalfEven(x) {
  const f = Math.floor(x);
  const d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}

function setBit(bytes, bit, on) {
  const i = Math.floor(bit / 8);
  const m = 1 << (bit % 8);
  bytes[i] = on ? (bytes[i] | m) : (bytes[i] & ~m & 0xff);
}

// Little-endian bit field: lowest bit at start_bit, higher bits in increasing bit numbers.
function putLittle(bytes, start, length, value) {
  for (let k = 0; k < length; k++) setBit(bytes, start + k, Math.floor(value / 2 ** k) % 2 === 1);
}

// Big-endian byte-aligned field: most significant byte first.
function putBig(bytes, start, length, value) {
  if (start % 8 || length % 8) fail('big-endian field must be byte aligned');
  const n = length / 8;
  const o = start / 8;
  for (let i = 0; i < n; i++) bytes[o + i] = Math.floor(value / 2 ** (8 * (n - 1 - i))) % 256;
}

// Raw value of a physical value: clamped to the field's min/max, then to the bits it has.
function rawOf(field, value) {
  let v = Number(value);
  if (!Number.isFinite(v)) fail(`${field.name}: not a number: ${value}`);
  if (field.min !== undefined) v = Math.max(field.min, v);
  if (field.max !== undefined) v = Math.min(field.max, v);
  const factor = field.factor === undefined ? 1 : field.factor;
  const offset = field.offset || 0;
  const raw = roundHalfEven((v - offset) / factor);
  return Math.min(2 ** field.length - 1, Math.max(0, raw));
}

function encodeField(bytes, field, value) {
  if (field.kind === 'ascii') {
    const n = field.length / 8;
    const s = String(value);
    if (/[^\x00-\x7f]/.test(s)) fail(`${field.name}: ASCII only`);
    const o = field.start_bit / 8;
    for (let i = 0; i < n; i++) bytes[o + i] = i < s.length ? s.charCodeAt(i) : 0x20;
    return;
  }
  const raw = rawOf(field, value);
  if (field.byte_order === 'big') putBig(bytes, field.start_bit, field.length, raw);
  else putLittle(bytes, field.start_bit, field.length, raw);
}

// CRC-8 table, non-reflected, as the description in controls.json says.
function crc8Table(poly) {
  const t = [];
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 0x80) ? (((c << 1) ^ poly) & 0xff) : ((c << 1) & 0xff);
    t.push(c);
  }
  return t;
}

function findSignal(controls, name) {
  const s = (controls.signals || []).find((x) => x.name === name);
  if (s) return s;
  const reason = (controls.not_available || {})[name];
  if (reason !== undefined) fail(`not available for this family: ${reason}`);
  fail(`no signal ${name}`);
  return null;
}

function findMessage(controls, name) {
  const m = (controls.messages || []).find((x) => x.name === name);
  if (!m) fail(`no message ${name}`);
  return m;
}

function resolveChecksum(controls, message) {
  const ref = message.checksum;
  const d = (controls.checksums || {})[ref.algorithm];
  if (!d) fail(`no checksum ${ref.algorithm}`);
  if (d.kind !== 'crc8') fail(`checksum kind ${d.kind} is not implemented`);
  if (d.reflected) fail('reflected CRC-8 is not implemented');
  if ((ref.byte || 0) !== 0) fail('checksum byte must be 0 (docs/CONTROLS.md describes byte 0)');
  return {
    table: crc8Table(parseHexNumber(d.polynomial, 'polynomial')),
    finalXor: parseHexNumber(d.final_xor || '0x00', 'final_xor'),
    dataId: parseHexNumber(ref.data_id, 'data_id'),
  };
}

// One message kind: keeps its alive counter; each next() gives the frame to send now.
class FrameSender {
  constructor(controls, messageName, values) {
    this.message = findMessage(controls, messageName);
    this.bus = this.message.bus || (controls.buses && controls.buses[0] && controls.buses[0].name);
    this.id = String(this.message.id).toUpperCase();
    this.extended = !!this.message.extended;
    this.init = bytesFromHex(this.message.init || '', this.message.length);
    this.checksum = this.message.checksum ? resolveChecksum(controls, this.message) : null;
    this.n = 0;
    this.setValues(values || {});
  }

  setValues(values) {
    const fields = this.message.fields || [];
    for (const k of Object.keys(values)) {
      if (!fields.some((f) => f.name === k)) fail(`message ${this.message.name} has no field ${k}`);
    }
    const bytes = this.init.slice();
    for (const f of fields) {
      if (Object.prototype.hasOwnProperty.call(values, f.name)) encodeField(bytes, f, values[f.name]);
      else if (f.default !== undefined) encodeField(bytes, f, f.default);
    }
    this.base = bytes;
  }

  // The frame for the next send: counter advanced, checksum last.
  next() {
    const b = this.base.slice();
    const c = this.message.counter;
    if (c) {
      const span = c.max - c.min + 1;
      putLittle(b, c.start_bit, c.length, c.min + (this.n % span));
    }
    this.n++;
    if (this.checksum) {
      const { table, finalXor, dataId } = this.checksum;
      let r = 0;
      for (const x of [dataId & 0xff, (dataId >> 8) & 0xff]) r = table[r ^ x];
      for (let i = 1; i < b.length; i++) r = table[r ^ b[i]];
      b[0] = (r ^ finalXor) & 0xff;
    }
    return { bus: this.bus, id: this.id, extended: this.extended, data: b };
  }
}

// What a signal asks for: a list of { message, values, period_ms } to keep sending.
// enum: arg is a state name (an empty list means send nothing); number: arg is the physical value.
function plan(controls, signalName, arg) {
  const s = findSignal(controls, signalName);
  if (s.kind === 'enum') {
    const st = (s.states || {})[arg];
    if (!st) fail(`${signalName} takes one of ${Object.keys(s.states || {}).join(', ')}`);
    return (st.send || []).map((x) => ({
      message: x.message, values: { ...(x.fields || {}) }, period_ms: findMessage(controls, x.message).cycle_ms || 0,
    }));
  }
  if (s.kind === 'number') {
    const v = Number(arg);
    if (!Number.isFinite(v)) fail(`${signalName}: not a number`);
    if (v < s.min || v > s.max) fail(`${signalName}: ${v} is outside ${s.min}..${s.max}`);
    return [{
      message: s.message, values: { ...(s.with || {}), [s.field]: v },
      period_ms: findMessage(controls, s.message).cycle_ms || 0,
    }];
  }
  fail(`signal ${signalName} has an unknown kind`);
  return [];
}

// The requirements of a signal that are not met. active: { signalName: state or value } of what is being sent.
function missingRequirements(controls, signalName, active) {
  const s = findSignal(controls, signalName);
  return (s.requires || []).filter((r) => active[r.signal] !== r.state).map((r) => `${r.signal} ${r.state}`);
}

module.exports = {
  FrameSender, plan, missingRequirements, crc8Table, bytesFromHex, rawOf, encodeField, roundHalfEven,
};
