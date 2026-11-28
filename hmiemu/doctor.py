"""The 'doctor' command (docs/INTERFACE.md): reports what a family needs on this machine and what is missing. It installs nothing.

    python -m hmiemu doctor <family> [--json] [--work DIR]

With --json one line: {"event":"doctor","family":...,"ok":...,"requirements":[{"id","name","why","present","version","install":{...}}]}.
Extra fields per requirement: "optional" (the family runs without it, slower or without a developer option), "needs" (ids that must be
there first), "detail" (what the check found). "ok" is true when every requirement that is not optional is present. What each
requirement is and how it is checked is in requirements.py."""
import json
import sys

from . import requirements as R


def report(family, work, env=None):
    """The doctor event for a family (a dict)."""
    p = R.Paths(work, env); chk = R.Checker(p); reqs = []
    for rid, name, why, optional in R.requirement_list(family):
        present, version, detail = chk.check(rid)
        reqs.append({'id': rid, 'name': name, 'why': why, 'present': bool(present), 'version': version, 'optional': optional,
                     'needs': R.NEEDS.get(rid, []), 'detail': detail, 'install': R.install_info(rid, p)})
    return {'event': 'doctor', 'family': family, 'ok': all(r['present'] for r in reqs if not r['optional']), 'work': p.work, 'requirements': reqs}


def format_text(ev):
    out = ['%s: %s' % (ev['family'], 'everything needed is there' if ev['ok'] else 'something is missing')]
    for r in ev['requirements']:
        mark = 'ok     ' if r['present'] else ('missing' if not r['optional'] else 'absent ')
        out.append('  [%s] %s%s%s' % (mark, r['name'], '  (%s)' % r['version'] if r['version'] else '', '  - optional' if r['optional'] else ''))
        out.append('            %s' % r['why'])
        if not r['present']:
            if r['detail']: out.append('            found: %s' % r['detail'])
            ins = r['install']
            out.append('            to fix (%s, %s, %s):' % (ins['how'], ins['size'], ins['time'] or 'quick'))
            for c in ins['commands']: out.append('              %s' % c)
    if not ev['ok']: out.append('python -m hmiemu install %s    installs what it can; the rest needs you.' % ev['family'])
    return '\n'.join(out)


def main(args):
    family = args.family
    if family not in R.FAMILIES:
        msg = 'unknown family %r (known: %s)' % (family, ', '.join(R.FAMILIES))
        if args.json: print(json.dumps({'event': 'error', 'error': msg}, separators=(',', ':')), flush=True)
        else: print(msg, file=sys.stderr)
        return 2
    ev = report(family, args.work)
    if args.json: print(json.dumps(ev, separators=(',', ':')), flush=True)
    else: print(format_text(ev), flush=True)
    return 0
