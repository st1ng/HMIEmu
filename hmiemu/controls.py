"""The 'controls' command: prints the family's controls file, hmiemu/families/<family>/controls.json (docs/CONTROLS.md); with --json
as one line, else indented."""
import json
import os
import sys

FAM_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'families')


def main(args):
    p = os.path.join(FAM_DIR, args.family.replace('-', '_'), 'controls.json')
    if not os.path.exists(p):
        print(json.dumps(dict(event='done', ok=False, error='no controls for family %r' % args.family), separators=(',', ':')), flush=True)
        return 1
    c = json.load(open(p))
    if args.json: print(json.dumps(c, separators=(',', ':')), flush=True)
    else: json.dump(c, sys.stdout, indent=1); print()
    return 0
