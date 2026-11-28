'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const C = require('../lib/controls');

// The real description is in the repository (hmiemu/families/g30_high/controls.json); read it when present,
// otherwise use a small invented one so the test runs anywhere.
const real = path.join(__dirname, '..', '..', 'hmiemu', 'families', 'g30_high', 'controls.json');
const controls = fs.existsSync(real) ? JSON.parse(fs.readFileSync(real, 'utf8')) : null;
const hex = (b) => Buffer.from(b).toString('hex').toUpperCase();

// Frames printed by `python3 -m hmiemu probe g30-high ...` and by hmiemu/probe.py's Message class (counter 0, 1, 2).
// Recorded once; the Python side is the reference for the encoding.
test('frames equal the ones hmiemu/probe.py produces (g30-high)', { skip: !controls && 'no controls file' }, () => {
  const seq = (name, values, n) => {
    const s = new C.FrameSender(controls, name, values);
    return Array.from({ length: n }, () => hex(s.next().data));
  };
  assert.deepStrictEqual(seq('vehicle_state_03C', { vehicle_state: 10 }, 3), ['2900000000010A00', '7401000000010A00', '9302000000010A00']);
  assert.deepStrictEqual(seq('speed_1A1', { speed: 100 }, 3), ['0000001901', '0001001901', '0002001901']);
  assert.deepStrictEqual(seq('speed_1A1', { speed: 400 }, 1), ['0000006401']);
  assert.deepStrictEqual(seq('engine_0F3', { rpm: 1000, engine_state: 2 }, 3), ['1940062000000000', '4441062000000000', 'A342062000000000']);
  assert.deepStrictEqual(seq('vehicle_number_380', {}, 1), ['484D49454D5537']);
  assert.deepStrictEqual(seq('network_management_510', {}, 1), ['5010FFFFFFFFFFFF']);
});

test('checksum by hand: 03C counter 0 with data id 0x00C5', { skip: !controls && 'no controls file' }, () => {
  // Register from 0 over the data id (0xC5, then 0x00), then bytes 1..7 of the frame 29 00 00 00 00 01 0A 00.
  const t = C.crc8Table(0x1d);
  let r = 0;
  for (const x of [0xc5, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x0a, 0x00]) r = t[r ^ x];
  assert.strictEqual(r, 0x29);
});

test('CRC-8 table matches a bit-by-bit computation', () => {
  const slow = (poly, bytes) => {
    let r = 0;
    for (const x of bytes) {
      r ^= x;
      for (let k = 0; k < 8; k++) r = r & 0x80 ? ((r << 1) ^ poly) & 0xff : (r << 1) & 0xff;
    }
    return r;
  };
  const t = C.crc8Table(0x2f);
  let r = 0;
  for (const x of [1, 2, 3, 250, 99]) r = t[r ^ x];
  assert.strictEqual(r, slow(0x2f, [1, 2, 3, 250, 99]));
});

test('little-endian field across bytes, factor and offset', () => {
  const b = [0, 0, 0, 0, 0];
  C.encodeField(b, { name: 'speed', start_bit: 16, length: 16, byte_order: 'little', factor: 0.015625, offset: 0 }, 100);
  assert.deepStrictEqual(b, [0, 0, 0x00, 0x19, 0]);
  const c = [0, 0];
  C.encodeField(c, { name: 'x', start_bit: 4, length: 8, byte_order: 'little', factor: 2, offset: -10 }, 30); // raw 20
  assert.deepStrictEqual(c, [0x40, 0x01]); // raw 20 at bit 4: its low nibble sits in the high nibble of byte 0
});

test('values are clamped to the field min/max and to the bits', () => {
  const f = { name: 'speed', start_bit: 16, length: 16, factor: 0.015625, min: 0, max: 400 };
  assert.strictEqual(C.rawOf(f, 500), 400 * 64);
  assert.strictEqual(C.rawOf(f, -5), 0);
  const g = { name: 'counter', start_bit: 8, length: 4 };
  assert.strictEqual(C.rawOf(g, 99), 15);
});

test('ASCII field is padded with spaces, big endian', () => {
  const b = [0, 0, 0, 0, 0, 0, 0];
  C.encodeField(b, { name: 'vin7', start_bit: 0, length: 56, byte_order: 'big', kind: 'ascii' }, 'AB');
  assert.deepStrictEqual(b, [0x41, 0x42, 0x20, 0x20, 0x20, 0x20, 0x20]);
});

test('big-endian numeric field', () => {
  const b = [0, 0, 0, 0];
  C.encodeField(b, { name: 'n', start_bit: 8, length: 16, byte_order: 'big', factor: 1 }, 0x1234);
  assert.deepStrictEqual(b, [0, 0x12, 0x34, 0]);
});

test('rounding is half to even, as Python round()', () => {
  assert.strictEqual(C.roundHalfEven(2.5), 2);
  assert.strictEqual(C.roundHalfEven(3.5), 4);
  assert.strictEqual(C.roundHalfEven(2.4), 2);
  assert.strictEqual(C.roundHalfEven(-0.5), 0);
});

test('plan: enum state sends its messages with their fields; off sends nothing', { skip: !controls && 'no controls file' }, () => {
  const on = C.plan(controls, 'ignition', 'on');
  assert.deepStrictEqual(on.map((x) => x.message), ['network_management_510', 'vehicle_state_03C', 'vehicle_number_380']);
  assert.deepStrictEqual(on[1].values, { vehicle_state: 10 });
  assert.strictEqual(on[1].period_ms, 100);
  assert.deepStrictEqual(C.plan(controls, 'ignition', 'off'), []);
  assert.throws(() => C.plan(controls, 'ignition', 'maybe'), /takes one of/);
});

test('plan: number signal sets its field plus the fixed values; range checked', { skip: !controls && 'no controls file' }, () => {
  const [p] = C.plan(controls, 'rpm', 1000);
  assert.deepStrictEqual(p, { message: 'engine_0F3', values: { engine_state: 2, rpm: 1000 }, period_ms: 20 });
  assert.throws(() => C.plan(controls, 'speed', 261), /outside 0..260/);
  assert.throws(() => C.plan(controls, 'gear', 'D'), /not available for this family: the gear/);
});

test('requirements: speed needs ignition on', { skip: !controls && 'no controls file' }, () => {
  assert.deepStrictEqual(C.missingRequirements(controls, 'speed', {}), ['ignition on']);
  assert.deepStrictEqual(C.missingRequirements(controls, 'speed', { ignition: 'off' }), ['ignition on']);
  assert.deepStrictEqual(C.missingRequirements(controls, 'speed', { ignition: 'on' }), []);
});

test('a sender with a counter and a checksum, on an invented description', () => {
  const d = {
    buses: [{ name: 'k-can' }],
    checksums: { c8: { kind: 'crc8', polynomial: '0x07', reflected: false, final_xor: '0x55' } },
    messages: [{
      name: 'm', id: '2A0', length: 3, cycle_ms: 10, init: '000000',
      fields: [{ name: 'v', start_bit: 16, length: 8, byte_order: 'little', factor: 1 }],
      counter: { start_bit: 8, length: 4, min: 0, max: 2 },
      checksum: { algorithm: 'c8', byte: 0, data_id: '0x0012' },
    }],
  };
  const s = new C.FrameSender(d, 'm', { v: 7 });
  const f1 = s.next();
  const f2 = s.next();
  const f3 = s.next();
  assert.deepStrictEqual(f1.data.slice(1), [0x00, 0x07]);
  assert.deepStrictEqual(f2.data.slice(1), [0x01, 0x07]);
  assert.deepStrictEqual(f3.data.slice(1), [0x02, 0x07]);
  assert.deepStrictEqual(s.next().data.slice(1), [0x00, 0x07]); // wraps from max 2 back to min 0
  assert.strictEqual(f1.id, '2A0');
  const s2 = new C.FrameSender(d, 'm', { v: 7 });
  s2.next(); s2.next(); const f4 = s2.next(); // third frame: counter 2
  const t = C.crc8Table(0x07);
  let r = 0;
  for (const x of [0x12, 0x00, 0x02, 0x07]) r = t[r ^ x];
  assert.strictEqual(f4.data[0], (r ^ 0x55) & 0xff);
  const s3 = new C.FrameSender(d, 'm', { v: 7 });
  s3.next();
  const again = s3.next(); // counter 1: not the same as the first frame
  assert.notDeepStrictEqual(again.data, f1.data);
  s.setValues({ v: 9 });
  assert.strictEqual(s.next().data[2], 9);
});

test('a frame with fields not set keeps the message init and field defaults', () => {
  const d = {
    buses: [{ name: 'k-can' }],
    messages: [{ name: 'x', id: '1', length: 2, init: 'ff00', fields: [{ name: 'a', start_bit: 0, length: 4, default: 3 }] }],
  };
  assert.deepStrictEqual(new C.FrameSender(d, 'x', {}).next().data, [0xf3, 0x00]);
  assert.deepStrictEqual(new C.FrameSender(d, 'x', { a: 1 }).next().data, [0xf1, 0x00]);
  assert.throws(() => new C.FrameSender(d, 'x', { b: 1 }), /has no field b/);
});
