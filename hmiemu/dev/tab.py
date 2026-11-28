"""Print a u16 little-endian table: tab.py <file> <offset> [count]"""
import sys, struct
d = open(sys.argv[1], 'rb').read(); o = int(sys.argv[2], 0); n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
print(' '.join('%03X' % v for v in struct.unpack_from('<%dH' % n, d, o)))
