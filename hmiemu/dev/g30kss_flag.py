# g30kss_flag.py (developers only): debugger script for families/g30_mid/run_both.sh (KPY=<this file>): sets the function processor's "configuration ready" flag
# (01A0C541) FT seconds after start - the stand-in for the remote device manager's last step, which needs the module behind the
# MCU's remote handler. Then runs for GO - 8 seconds.
import sys, os, struct, time
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'run', 'qgdb.py')).read().replace("if __name__ == '__main__':", 'if 0:'))
g = G(1235); g.go(float(os.environ.get('FT', '14')))
g.cmd('M1a0c541,1:01'); print('flag set at tick', struct.unpack('<I', g.mem(0xdf74, 4))[0], flush=True)
g.go(float(os.environ.get('GO', '20')) - 8)
