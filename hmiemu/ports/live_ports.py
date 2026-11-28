"""live_ports.py <family> <folder> [--work DIR] [--json]: the CAN and MOST ports of an F-series lab run (run_live.sh with LIVE=1).

The F-series families (mini-f5x-hud, bmw-f3x-6wa, bmw-6wb) are not started by `run` yet (no live renderer), but their runners take the bus
as it comes: HudRun HUD_CAN_LIVE, mipsrun.py MIPS_CAN_LIVE and MIPS_INIC_LIVE, inic.py INIC_LIVE read <folder>/can.in and <folder>/most.in as
they grow and write what the unit sends to can.out and most.out (hmiemu/run/livefile.py). This command opens the same UDP ports as `run`
(docs/INTERFACE.md, "Ports"), bridges them to those files and announces them as `run` does: a `ports` event and
<work>/<family>/run/ports.json (with this process's pid), so that outside senders (probe, bridge livi, the app's bus panels) reach the unit the
same way as the G-series. It ends on SIGTERM, Ctrl-C, end of input, or when --parent's process has ended."""
import argparse
import json
import os
import select
import signal
import sys
import time

from hmiemu.families import registry
from hmiemu.ports.endpoints import CanFileBridge, MostFileBridge
from hmiemu.run.events import Events

FAMILIES = ('mini-f5x-hud', 'bmw-f3x-6wa', 'bmw-6wb')


def alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog='live_ports')
    ap.add_argument('family', choices=FAMILIES); ap.add_argument('folder')
    ap.add_argument('--work', default=os.environ.get('HMIEMU_WORK') or os.path.expanduser('~/.hmiemu'))
    ap.add_argument('--parent', type=int, default=0, help='end when this process has ended')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    ev = Events(a.json); fam = registry.by_id(a.family)
    os.makedirs(a.folder, exist_ok=True)
    can = CanFileBridge('k-can', ev); can.attach(os.path.join(a.folder, 'can'))
    most = None
    if 'most' in fam['ports']: most = MostFileBridge(); most.attach(os.path.join(a.folder, 'most'))
    p = dict(can=[dict(bus=can.bus, kind='udp', port=can.sock.getsockname()[1])])
    if most: p['most'] = dict(kind='udp', port=most.sock.getsockname()[1])
    ev.emit('ports', **p)
    rd = os.path.join(a.work, a.family, 'run'); os.makedirs(rd, exist_ok=True); pf = os.path.join(rd, 'ports.json')
    with open(pf + '.tmp', 'w') as f: json.dump(dict(p, pid=os.getpid(), lab=True), f)
    os.replace(pf + '.tmp', pf)
    stop = []
    signal.signal(signal.SIGTERM, lambda *x: stop.append('SIGTERM')); signal.signal(signal.SIGINT, lambda *x: stop.append('SIGINT'))
    stdin_ok = not sys.stdin.isatty() and a.parent == 0; t_check = 0
    try:
        while not stop:
            rs = [can.sock] + ([most.sock] if most else []) + ([sys.stdin.fileno()] if stdin_ok else [])
            try: r = select.select(rs, [], [], 0.05)[0]
            except InterruptedError: r = []
            for x in r:
                if x is can.sock: can.on_datagrams()
                elif most and x is most.sock: most.on_datagrams()
                elif x == sys.stdin.fileno() and not os.read(0, 4096): stop.append('end of input')
            can.poll()
            if most: most.poll()
            if a.parent and time.time() - t_check > 1:
                t_check = time.time()
                if not alive(a.parent): stop.append('the run ended')
    finally:
        can.detach()
        if most: most.detach()
        try:
            if json.load(open(pf)).get('pid') == os.getpid(): os.unlink(pf)
        except (OSError, ValueError): pass
        ev.log('ports closed (%s); CAN received %d, sent by the unit %d%s' % (stop[0] if stop else 'error', can.rx, can.tx,
               '; MOST received %d, sent by the unit %d' % (most.rx, most.tx) if most else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
