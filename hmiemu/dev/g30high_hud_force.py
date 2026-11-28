"""g30high_hud_force.py: debugger script for the G30 High graphics unit (GPY= of families/g30_high/run_both.sh, HUDFORCE=1 of
families/g30_high/run_picture.sh; unit 3314 version 005_010_007, port 1234). An experiment, not a model: it makes the HMI take the head-up
display's status "start-up" (1) for "display on" (3), by swapping the two values in the table the HMI's events are made from
(00887DE0 / 00887DE2; signal E0h -> evHC_Status_*), at the first call of the HMI's render method (001C9D1A). The function
processor's HUD driver does not get beyond "start-up" on the emulated board yet (see docs/families/); with this
the HMI shows what it draws for the HUD once the projector reports its display on. GO = seconds to run."""
import os, time
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'run', 'qgdb.py')).read().replace("if __name__ == '__main__':", 'if 0:'))
g = G(1234); t = time.time(); T = float(os.environ.get('GO', '20')); BP = 0x1C9D1A
try:
    g.cmd('Z1,%x,2' % BP); g.bps.add(BP); r = g.go(T)
    if r[1]: print('hud force at %.1f s: table %s ->' % (time.time() - t, g.mem(0x887ddf, 6).hex()), g.cmd('M887de0,1:7f'), g.cmd('M887de2,1:01'), g.mem(0x887ddf, 6).hex(), flush=True)
    g.cmd('z1,%x,2' % BP); g.bps.clear()
    if time.time() - t < T: g.go(T - (time.time() - t))
except ConnectionError: pass
