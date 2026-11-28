'use strict';
const test = require('node:test');
const assert = require('node:assert');
const P = require('../lib/ports');

test('CAN encode: standard frame layout', () => {
  const b = P.encodeCan('1A1', [0x00, 0x11, 0x22, 0x33, 0x44]);
  assert.strictEqual(b.length, 16);
  assert.deepStrictEqual([...b.subarray(0, 4)], [0xa1, 0x01, 0, 0]);
  assert.strictEqual(b[4], 5);
  assert.deepStrictEqual([...b.subarray(5, 8)], [0, 0, 0]);
  assert.deepStrictEqual([...b.subarray(8, 16)], [0, 0x11, 0x22, 0x33, 0x44, 0, 0, 0]);
});

test('CAN encode: extended flag, hex data string', () => {
  const b = P.encodeCan('18DAF110', '0211', true);
  assert.strictEqual(b.readUInt32LE(0), (0x80000000 | 0x18daf110) >>> 0);
  assert.strictEqual(P.encodeCan(0x12345, []).readUInt32LE(0) >>> 31, 1); // too big for 11 bit: extended automatically
});

test('CAN round trip', () => {
  const d = P.decodeCan(P.encodeCan('7FF', [1, 2, 3, 4, 5, 6, 7, 8]));
  assert.deepStrictEqual(d, { id: 0x7ff, extended: false, data: [1, 2, 3, 4, 5, 6, 7, 8] });
  const e = P.decodeCan(P.encodeCan('1FFFFFFF', [], true));
  assert.strictEqual(e.extended, true);
  assert.strictEqual(e.id, 0x1fffffff);
});

test('CAN rejects bad input', () => {
  assert.throws(() => P.encodeCan('1A1', new Array(9).fill(0)));
  assert.throws(() => P.encodeCan('zz', []));
  assert.throws(() => P.encodeCan('1A1', 'abc'));
  assert.throws(() => P.encodeCan('800', [], false));
  assert.throws(() => P.decodeCan(Buffer.alloc(15)));
});

test('MOST encode/decode big endian', () => {
  const b = P.encodeMost({ device: 0x0401, fblock: 0x22, inst: 1, func: 0x0c01, op: 2, data: [9, 8, 7] });
  assert.deepStrictEqual([...b], [0x04, 0x01, 0x22, 0x01, 0x0c, 0x01, 0x02, 0x00, 0x03, 9, 8, 7]);
  assert.deepStrictEqual(P.decodeMost(b), { device: 0x0401, fblock: 0x22, inst: 1, func: 0x0c01, op: 2, data: [9, 8, 7] });
  assert.throws(() => P.decodeMost(Buffer.alloc(4)));
});

test('power datagram is text', () => {
  assert.strictEqual(P.encodePower(true).toString(), 'on');
  assert.strictEqual(P.encodePower(false).toString(), 'off');
});

test('JSON line parser: split chunks, blank lines, non-JSON', () => {
  const p = new P.JsonLineParser();
  assert.deepStrictEqual(p.push('{"event":"lo'), []);
  assert.deepStrictEqual(p.push('g","text":"a"}\n\n{"event":"state","state":"running"}\nhello\n'), [
    { event: 'log', text: 'a' }, { event: 'state', state: 'running' }, { event: 'raw', text: 'hello' }]);
  assert.deepStrictEqual(p.push('{"event":"done","ok":true}'), []);
  assert.deepStrictEqual(p.end(), [{ event: 'done', ok: true }]);
  assert.deepStrictEqual(new P.JsonLineParser().push('[1]\r\n'), [{ event: 'raw', text: '[1]' }]);
});

test('command line splitting', () => {
  assert.deepStrictEqual(P.splitCommandLine('python3 -m hmiemu'), ['python3', '-m', 'hmiemu']);
  assert.deepStrictEqual(P.splitCommandLine('node "/a b/m.js" \'x y\''), ['node', '/a b/m.js', 'x y']);
  assert.throws(() => P.splitCommandLine('node "oops'));
});
