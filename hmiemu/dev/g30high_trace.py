"""g30high_trace.py: debugger script (PY= / KPY=) for the G30 High function processor on the minikss board (port 1235): prints every
call of the firmware's trace function (01074C92 in unit 3313 version 005_010_007; BP=<hex> for another version) - module, level,
format string and the first arguments - whatever the trace levels are. Stopping at each call shifts the firmware's timing a
little, which the link to the graphics unit can notice. GO = seconds without a trace call after which it ends, N = most calls."""
import os, struct
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'run', 'qgdb.py')).read().replace("if __name__ == '__main__':", 'if 0:'))
g = G(1235); A = int(os.environ.get('BP', '1074c92'), 16); g.cmd('Z1,%x,2' % A)
last = None; rep = 0
for i in range(int(os.environ.get('N', '400'))):
    r, hit = g.go(float(os.environ.get('GO', '15')))
    if not hit: break
    v = g.regs(); s = g.mem(v[2], 100).split(b'\0')[0].decode('latin1').strip()
    a = [struct.unpack('<I', g.mem(v[13] + 4 * k, 4))[0] for k in range(4)]
    line = 'trace mod %d lvl %d: %s | %x %x %x %x' % (v[0], v[1], s, v[3], a[0], a[1], a[2])
    if line != last: print(line, flush=True); last = line
    g.cmd('z1,%x,2' % A); g.cmd('s'); g.cmd('Z1,%x,2' % A)
