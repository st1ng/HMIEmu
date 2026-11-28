#!/usr/bin/env python3
"""pip_template.py <guidance sender sources> <out dir> [--size 800x480]: a copy of the guidance sender's sources (kombi.h and what it
includes) whose route template also asks the cluster for the head unit's picture-in-picture video, the way the car's own
navigation does (after NBT-AAD's pull request 232, native_methods.inc, checked here on the emulated G30 "IC High"):
  before the route: method 2 "check resource" and method 3 "set resource" for resource 02000000 (type 2, the video:
    width, height, colour depth 0, packaging 1);
  each detailed maneuver (method 000B, model type 7): its "high guidance" resource, bytes 35..38, FFFFFFFF -> 02000000.
With that the cluster's guiding step reaches 3 near the turn (the template's thresholds 10000 / 3000 / 180 / 70 m against the
route position), it switches its video input on and shows the video in place of the right dial (or in the head-up display).
For test benches (hmiemu/families/g30_high/run_guidance.sh PIP=1); the plugin itself is not changed."""
import re, shutil, sys, glob, os
src, out = sys.argv[1:3]; W, H = map(int, (sys.argv[sys.argv.index('--size') + 1] if '--size' in sys.argv else '800x480').split('x'))
os.makedirs(out, exist_ok=True)
for f in glob.glob(src + '/*.h'): shutil.copy(f, out)
p = out + '/kombitemplate.h'; s = open(p).read(); n = 0
def fix(m):
    global n
    v = [int(x) for x in m.group(2).replace('\n', '').split(',')]
    if len(v) == 71 and v[8] == 7 and v[35:39] == [255] * 4: v[35:39] = [2, 0, 0, 0]; n += 1
    return 'static const uint8_t %s[] = {%s}' % (m.group(1), ','.join(map(str, v)))
s = re.sub(r'static const uint8_t (\w+)\[\] = \{([^}]*)\}', fix, s)
check = [0, 0, 0, 200, 2, 0, 0, 0, 2]
setr = check + [0, 0, 0, 11, 0, 0, 0, 3, 2, 0, 0, 0, 2, W >> 8, W & 255, H >> 8, H & 255, 0, 1]
add = 'static const uint8_t pip_check[] = {%s};\nstatic const uint8_t pip_set[] = {%s};\n' % (','.join(map(str, check)), ','.join(map(str, setr)))
a = 'static const Frame phase_b[] = {\n'; assert a in s and n
s = s.replace(a, add + a + '    { 0x0002, pip_check, %d },\n    { 0x0003, pip_set, %d },\n' % (len(check), len(setr)))
k = int(re.search(r'phase_b_count = (\d+);', s).group(1)); s = s.replace('phase_b_count = %d;' % k, 'phase_b_count = %d;' % (k + 2))
open(p, 'w').write(s); print('%d detailed maneuvers with the video resource, %d frames' % (n, k + 2))
