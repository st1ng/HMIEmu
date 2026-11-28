// NRV2B (UCL, 8-bit bit buffer) decompressor for BMW SWFL payloads.  usage: nrv2b <in> <out> [skip]
// The payload may be a sequence of independently compressed blocks; after an end marker decoding restarts at the next byte.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const unsigned char *src; static size_t ilen, n;
static unsigned bb;
static int getbit(void) {
  if (bb & 0x7f) bb <<= 1; else { if (ilen >= n) return -1; bb = src[ilen++] * 2 + 1; }
  return (bb >> 8) & 1;
}
int main(int argc, char **argv) {
  if (argc < 3) return 2;
  FILE *f = fopen(argv[1], "rb"); if (!f) return 1;
  fseek(f, 0, SEEK_END); n = ftell(f); fseek(f, 0, SEEK_SET);
  unsigned char *in = malloc(n); if (fread(in, 1, n, f) != n) return 1; fclose(f);
  src = in; ilen = argc > 3 ? strtoul(argv[3], 0, 0) : 0;
  size_t cap = 256u << 20, olen = 0; unsigned char *dst = malloc(cap);
  int blocks = 0, bad = 0;
  while (ilen < n && !bad) {
    size_t base = olen; unsigned last = 1; bb = 0;
    for (;;) {
      int b;
      while ((b = getbit()) == 1) { if (ilen >= n || olen >= cap) { bad = 1; break; } dst[olen++] = src[ilen++]; }
      if (b < 0 || bad) { bad = 1; break; }
      unsigned off = 1;
      do { b = getbit(); if (b < 0) { bad = 1; break; } off = off * 2 + b; b = getbit(); if (b < 0) { bad = 1; break; } } while (!b);
      if (bad) break;
      if (off == 2) off = last;
      else {
        if (ilen >= n) { bad = 1; break; }
        off = (off - 3) * 256 + src[ilen++];
        if (off == 0xffffffffu) break;                 // end of block
        last = ++off;
      }
      unsigned len = getbit(); len = len * 2 + getbit();
      if (len == 0) { len = 1; do { len = len * 2 + getbit(); b = getbit(); if (b < 0) { bad = 1; break; } } while (!b); len += 2; }
      if (bad) break;
      len += off > 0xd00;
      if (off > olen - base || olen + len + 1 > cap) { bad = 1; break; }
      for (unsigned k = 0; k <= len; k++) { dst[olen] = dst[olen - off]; olen++; }
    }
    if (!bad) blocks++;
  }
  f = fopen(argv[2], "wb"); fwrite(dst, 1, olen, f); fclose(f);
  printf("%s: in %zu used %zu out %zu blocks %d%s\n", argv[1], n, ilen, olen, blocks, bad ? " (stopped on bad data)" : "");
  return 0;
}
