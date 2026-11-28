"""Command line of HMIEmu: python -m hmiemu <command> ... [--json] [--work DIR] (docs/INTERFACE.md).

Each command is one function here that hands the parsed arguments to hmiemu.<module>.main(args), which returns the exit code.
--json and --work are accepted before or after the command."""
import argparse
import importlib
import os
import subprocess
import sys

COMMANDS = {'scan': 'scan', 'doctor': 'doctor', 'install': 'install', 'setup': 'setup_cmd', 'run': 'run_cmd', 'probe': 'probe', 'controls': 'controls', 'bridge': 'bridge_cmd'}


def _common():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument('--json', action='store_true', default=argparse.SUPPRESS,
                   help='standard output carries only JSON lines, one object per line')
    p.add_argument('--work', metavar='DIR', default=argparse.SUPPRESS,
                   help='work folder (default: HMIEMU_WORK, else ~/.hmiemu)')
    return p


def parser():
    common = _common()
    p = argparse.ArgumentParser(prog='python -m hmiemu', parents=[common],
                                description='Runs instrument cluster and head-up display firmware from your own PSdZ data.')
    sub = p.add_subparsers(dest='command', metavar='<command>')
    sub.required = True
    s = sub.add_parser('scan', parents=[common], help='list the families found in a PSdZ folder')
    s.add_argument('psdz', help='the PSdZ data folder')
    s = sub.add_parser('doctor', parents=[common], help="report what a family needs and what is missing")
    s.add_argument('family')
    s = sub.add_parser('install', parents=[common], help="install a family's missing requirements")
    s.add_argument('family')
    s.add_argument('--only', metavar='ID,ID', help='only these requirements')
    s.add_argument('--dry-run', action='store_true', help='print the steps and commands without running them')
    s = sub.add_parser('setup', parents=[common], help="unpack a family's units into the work folder and build what the run needs")
    s.add_argument('family')
    s.add_argument('--psdz', required=True, metavar='FOLDER', help='the PSdZ data folder')
    s.add_argument('--variant', metavar='NAME', help='the variant (logistic name) to set up')
    s = sub.add_parser('run', parents=[common], help='start a family; runs until end of input or SIGTERM')
    s.add_argument('family')
    s.add_argument('--variant', metavar='NAME', help='the variant (logistic name or id) of a family that has variants (bmw-f3x-6wa)')
    s.add_argument('--raw-pictures', action='store_true',
                   help='also write every picture as <work>/<family>/out/<display>.rgb for a viewer that draws it itself (frame events carry "raw"); the PNG then follows four times a second')
    s = sub.add_parser('probe', parents=[common], help="send to a running family's ports like a test bench (see docs/CONTROLS.md)")
    s.add_argument('family')
    s.add_argument('what', help='ignition, speed, rpm, gear, can or guidance')
    s.add_argument('rest', nargs='*', help='the value(s)')
    s.add_argument('--period', type=float, metavar='MS', help='can: repeat every MS milliseconds')
    s.add_argument('--for', dest='for_s', type=float, metavar='SECONDS', help='stop after this long')
    s.add_argument('--port', type=int, help="the CAN port (default: from the run's announcement)")
    s.add_argument('--direction', choices=['right', 'left', 'straight'], help='guidance: the manoeuvre to show (with --street / --distance it stands still; default: a demonstration route)')
    s.add_argument('--target', choices=['cluster', 'hud'], help='guidance: which display the manoeuvre goes to, on a family that can choose (the MINI digital cluster: the HUD wins when it is selected)')
    s.add_argument('--street', metavar='TEXT', help='guidance: the street the manoeuvre leads into')
    s.add_argument('--distance', metavar='TEXT', help='guidance: the distance to the manoeuvre as a navigation writes it, for example "1.4km" or "300 m"')
    s = sub.add_parser('controls', parents=[common], help="print a family's controls (docs/CONTROLS.md)")
    s.add_argument('family')
    s = sub.add_parser('bridge', parents=[common], help="send to a running family's CAN port the vehicle signals of another program (LIVI, IDEmu)")
    s.add_argument('kind', choices=['livi', 'idemu'], help='the program whose values are sent')
    s.add_argument('family')
    s.add_argument('--socket', metavar='PATH', help="LIVI's core socket (default: LIVI_CORE_SOCKET, else LIVI's own location)")
    s.add_argument('--url', metavar='URL', help="idemu: IDEmu's web interface (default: IDEMU_URL, else http://127.0.0.1:8765)")
    s.add_argument('--ignition', action='store_true', help='also hold the ignition signal on')
    s.add_argument('--follow-ignition', action='store_true', help="idemu: the ignition signal follows IDEmu's terminal state (terminal 15 and 50 on, 30 and R off)")
    s.add_argument('--raw-can', action='store_true', help="idemu: IDEmu's own CAN frames go to the cluster's CAN port unchanged and the cluster's frames onto IDEmu's bus (no signals of ours; not with --ignition)")
    s.add_argument('--raw-most', action='store_true', help="idemu: the head unit's MOST messages to the cluster (HUD terminal and the cluster's blocks) go to the cluster's MOST port unchanged")
    s.add_argument('--most-network', action='store_true', help="idemu --raw-most: also play the MOST network master and the registry the cluster needs before it takes terminal calls (like probe guidance, but nothing is drawn from here)")
    s.add_argument('--can-tcp', type=int, metavar='PORT', help="idemu --raw-can: the TCP port of IDEmu's CAN bus (default: from its status)")
    s.add_argument('--forward', action='store_true', help="idemu: the head unit's own SOME/IP guidance frames go to the cluster unchanged (IDEmu's virtual cluster relays them to this command's gate); no guidance writer is used (implies --guidance)")
    s.add_argument('--guidance', action='store_true', help="also draw the navigation of LIVI or IDEmu on the cluster (SOME/IP; needs the guidance writer)")
    s.add_argument('--video', action='store_true', help="also send LIVI's manoeuvre as a picture over the display sink and the video port (implies --guidance)")
    s.add_argument('--video-source', choices=['drawn', 'aa-cluster'], default='drawn',
                   help="the picture --video sends: the bridge's own drawing (default) or LIVI's Android Auto cluster map (needs LIVI's video tap and ffmpeg; implies --video)")
    s.add_argument('--aa-tap', type=int, default=47980, metavar='PORT', help="the port of LIVI's video tap (LIVI_VIDEO_TAP), default 47980")
    s.add_argument('--left-hand-traffic', action='store_true', help='guidance: the country drives on the left (roundabouts, ramps)')
    s.add_argument('--for', dest='for_s', type=float, metavar='SECONDS', help='stop after this long')
    s.add_argument('--port', type=int, help="the CAN port (default: from the run's announcement)")
    return p


def _call(command, args):
    mod = importlib.import_module('hmiemu.' + COMMANDS[command])
    return mod.main(args)


def scan(args): return _call('scan', args)
def doctor(args): return _call('doctor', args)
def install(args): return _call('install', args)
def setup(args): return _call('setup', args)
def run(args): return _call('run', args)
def probe(args): return _call('probe', args)
def controls(args): return _call('controls', args)
def bridge(args): return _call('bridge', args)


NEEDS_PACKAGES = ('setup', 'run', 'probe', 'bridge')      # these use unicorn, numpy and Pillow (scan, doctor, install and controls need none of them)


def switch_python(args, argv):
    """The Python packages a set-up or a run needs (unicorn, numpy, Pillow) are installed by `install` into the private environment <work>/tools/venv,
    never into the Python that started HMIEmu (docs/INTERFACE.md, rule 3). So these commands run again under that Python (or HMIEMU_PYTHON, the one
    `doctor` checks) when it exists and is not the one running. Returns the exit code of that run, or None to carry on here."""
    if args.command not in NEEDS_PACKAGES or os.environ.get('HMIEMU_SAME_PYTHON'): return None
    from . import requirements
    p = requirements.Paths(args.work)
    exe = p.python
    if not os.path.isfile(exe) or os.path.abspath(sys.prefix) == os.path.abspath(p.venv): return None
    env = dict(os.environ); env['HMIEMU_SAME_PYTHON'] = '1'      # no second switch
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env['PYTHONPATH'] = root + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    cmd = [exe, '-m', 'hmiemu'] + list(argv)
    sys.stdout.flush(); sys.stderr.flush()
    if os.name == 'nt':
        try: return subprocess.call(cmd, env=env, cwd=root)
        except OSError: return None
    try: os.execve(exe, cmd, env)
    except OSError: return None


def main(argv=None):
    given = argv
    args = parser().parse_args(argv)
    args.json = getattr(args, 'json', False)
    args.work = os.path.abspath(os.path.expanduser(getattr(args, 'work', None) or os.environ.get('HMIEMU_WORK') or '~/.hmiemu'))
    if given is None:                                          # called as `python -m hmiemu`, not from a test
        code = switch_python(args, sys.argv[1:])
        if code is not None: return int(code)
    if getattr(args, 'only', None): args.only = [x for x in args.only.split(',') if x]
    code = {'scan': scan, 'doctor': doctor, 'install': install, 'setup': setup, 'run': run, 'probe': probe, 'controls': controls, 'bridge': bridge}[args.command](args)
    return int(code or 0)


if __name__ == '__main__':
    sys.exit(main())
