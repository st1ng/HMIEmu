'use strict';
// The raw pictures of `run --raw-pictures` (docs/INTERFACE.md, "frame"): <work>/<family>/out/<display>.rgb is a header of 16 bytes
// ('HMRG', width, height, picture number, each a 32-bit little endian number) and width x height x 3 bytes, R G B, top row first.
// A file is written whole and renamed, so a reader never sees half a picture.

const MAGIC = 'HMRG';
const HEADER = 16;
const MAX_SIDE = 8192;

// -> { width, height, n, offset } or null when the bytes are not a picture of that layout
function parseRaw(buf) {
  if (!buf || buf.length < HEADER || buf.toString('latin1', 0, 4) !== MAGIC) return null;
  const width = buf.readUInt32LE(4);
  const height = buf.readUInt32LE(8);
  const n = buf.readUInt32LE(12);
  if (!width || !height || width > MAX_SIDE || height > MAX_SIDE) return null;
  if (buf.length !== HEADER + width * height * 3) return null;
  return { width, height, n, offset: HEADER };
}

// Reads the raw file named by the newest `frame` event of each display, one read at a time per display: a read that is
// still going when more events come is followed by one read of the newest of them (the file is always the newest picture
// anyway, so the pictures in between are skipped and the viewer never lags behind).
class RawReader {
  constructor(readFile, deliver) {
    this.readFile = readFile; // (path) -> Promise<Buffer>
    this.deliver = deliver;   // ({ display, n, width, height, data: Uint8Array of the RGB bytes })
    this.state = new Map();
  }

  push(ev) {
    if (!ev || typeof ev.raw !== 'string' || typeof ev.display !== 'string') return;
    let st = this.state.get(ev.display);
    if (!st) { st = { busy: false, next: null }; this.state.set(ev.display, st); }
    if (st.busy) { st.next = ev; return; }
    st.busy = true;
    Promise.resolve()
      .then(() => this.readFile(ev.raw))
      .then((buf) => {
        const h = parseRaw(buf);
        if (h) {
          this.deliver({
            display: ev.display, n: h.n, width: h.width, height: h.height,
            data: new Uint8Array(buf.buffer, buf.byteOffset + h.offset, h.width * h.height * 3),
          });
        }
      })
      .catch(() => { /* the file is gone (the run ended) or half-renamed: the next event brings another */ })
      .then(() => {
        st.busy = false;
        const nx = st.next; st.next = null;
        if (nx) this.push(nx);
      });
  }
}

module.exports = { MAGIC, HEADER, parseRaw, RawReader };
