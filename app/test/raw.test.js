'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { parseRaw, RawReader } = require('../lib/raw');

function picture(w, h, n, fill) {
  const b = Buffer.alloc(16 + w * h * 3, fill);
  b.write('HMRG', 0, 'latin1'); b.writeUInt32LE(w, 4); b.writeUInt32LE(h, 8); b.writeUInt32LE(n, 12);
  return b;
}

test('parseRaw: header and size', () => {
  assert.deepStrictEqual(parseRaw(picture(6, 4, 9, 1)), { width: 6, height: 4, n: 9, offset: 16 });
  assert.strictEqual(parseRaw(picture(6, 4, 9, 1).subarray(0, 40)), null, 'a short file');
  assert.strictEqual(parseRaw(Buffer.concat([picture(6, 4, 9, 1), Buffer.from([0])])), null, 'a long file');
  const bad = picture(6, 4, 9, 1); bad.write('XXXX', 0, 'latin1');
  assert.strictEqual(parseRaw(bad), null, 'not a picture');
  assert.strictEqual(parseRaw(picture(0, 4, 1, 0)), null);
  assert.strictEqual(parseRaw(null), null);
});

test('RawReader: delivers the bytes after the header, with the number of the file', async () => {
  const got = [];
  const r = new RawReader(async () => picture(6, 4, 7, 0x55), (f) => got.push(f));
  r.push({ event: 'frame', display: 'cluster', n: 5, raw: '/x/cluster.rgb' });
  await new Promise((res) => setImmediate(res)); await new Promise((res) => setImmediate(res));
  assert.strictEqual(got.length, 1);
  assert.strictEqual(got[0].n, 7, 'the picture in the file is newer than the event');
  assert.strictEqual(got[0].data.length, 6 * 4 * 3);
  assert.ok(got[0].data.every((x) => x === 0x55));
});

test('RawReader: one read at a time per display, the newest event follows', async () => {
  const reads = []; const releases = [];
  const read = (p) => new Promise((res) => { reads.push(p); releases.push(() => res(picture(2, 2, reads.length, 1))); });
  const got = [];
  const r = new RawReader(read, (f) => got.push(f.display + f.n));
  for (const n of [1, 2, 3, 4]) r.push({ display: 'cluster', n, raw: '/c' + n });
  r.push({ display: 'hud', n: 1, raw: '/h1' });
  await new Promise((res) => setImmediate(res));
  assert.deepStrictEqual(reads, ['/c1', '/h1'], 'the second to fourth cluster events wait');
  releases[0](); await new Promise((res) => setImmediate(res)); await new Promise((res) => setImmediate(res));
  assert.deepStrictEqual(reads, ['/c1', '/h1', '/c4'], 'only the newest of the waiting events is read');
});

test('RawReader: a missing file is skipped', async () => {
  const got = [];
  const r = new RawReader(async () => { throw new Error('ENOENT'); }, (f) => got.push(f));
  r.push({ display: 'cluster', n: 1, raw: '/gone' });
  await new Promise((res) => setImmediate(res)); await new Promise((res) => setImmediate(res));
  assert.deepStrictEqual(got, []);
  r.push({ display: 'cluster', n: 2, raw: '/gone' });   // and the reader still works afterwards
  await new Promise((res) => setImmediate(res));
});
