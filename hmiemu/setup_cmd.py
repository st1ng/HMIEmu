"""The 'setup' command (docs/INTERFACE.md): unpacks a family's units from the PSdZ folder into <work>/<family>/ and builds what
the run needs. Each family's steps are in hmiemu/families/<family>/recipe.py; steps whose outputs are up to date are skipped."""
import importlib
import json
import os

from hmiemu.run.events import Events
from hmiemu.setup import steps

# families whose set-up is implemented; the others answer with what is missing
READY = {'g30-high', 'rr-bo', 'supra-mid', 'g30-mid', 'mini-digital', 'g-basis-g45', 'bmw-6wb', 'mini-f5x-hud', 'bmw-f3x-6wa', 'hud-03', 'bmw-i8', 'ct-halo'}
NOT_READY = {
    'mini-f5x-basic': 'set-up for mini-f5x-basic is not implemented yet: the unit runs its application in the lab recipe (families/mini_f5x_basic/run_fr.sh) but its display, a Yamaha YGV641 sprite controller, is not modelled',
    'bmw-nsi-basic': 'set-up for bmw-nsi-basic is not implemented yet: the unit runs its application in the lab recipe (families/bmw_nsi_basic/run_fr.sh) but the display interface is not identified yet',
    'bmw-jci-basic': 'set-up for bmw-jci-basic is not implemented yet: the unit runs its operating system and storage drivers in the lab recipe (families/bmw_jci_basic/run_fr.sh) but restarts itself every 0.8 s and its display is not identified',
}


class Ctx:
    def __init__(self, args, fam):
        self.work = args.work; self.dir = os.path.join(args.work, fam); self.psdz = args.psdz; self.variant = getattr(args, 'variant', None)


def recipe(family):
    return importlib.import_module('hmiemu.families.%s.recipe' % family.replace('-', '_'))


def version_warnings(rec, infos):
    """A recipe may name the unit versions it was worked out with (VERIFIED = {unit id: version}): the addresses it holds (interrupt routines, coding places,
    patches) belong to them. A set-up with other versions of the units goes on, but says so."""
    out = []
    for info in infos.values():
        if not isinstance(info, dict) or 'unit' not in info or 'version' not in info: continue
        want = getattr(rec, 'VERIFIED', {}).get(info['unit'])
        ok = info['version'] in want if isinstance(want, (tuple, list, set, frozenset)) else info['version'] == want
        if want and not ok:
            out.append('WARNING: unit %s is version %s; this family was worked out with %s. Addresses the run depends on may be different (%s)'
                       % (info['unit'], info['version'], ' / '.join(want) if isinstance(want, (tuple, list, set, frozenset)) else want, getattr(rec, 'VERIFIED_NOTE', 'see the family document')))
    return out


def version_notes(rec, infos):
    """A recipe may say what does not work with a version of a unit (KNOWN_LIMITS = {(unit id, version): text}); the set-up says it, as a note."""
    lim = getattr(rec, 'KNOWN_LIMITS', {}); out = []
    for info in infos.values():
        if isinstance(info, dict) and (info.get('unit'), info.get('version')) in lim:
            out.append('NOTE: unit %s version %s: %s' % (info['unit'], info['version'], lim[(info['unit'], info['version'])]))
    return out


def setup_one(ev, args, fam, variant=None):
    """the set-up of one family into <work>/<family> (raises steps.SetupError); returns its recipe"""
    ctx = Ctx(args, fam)
    if variant: ctx.variant = variant
    os.makedirs(ctx.dir, exist_ok=True)
    if ctx.variant and fam != 'bmw-f3x-6wa': ev.log('variant %s: the newest version of each unit is used (variants with the same units are not told apart)' % ctx.variant)
    r = recipe(fam)
    steps.Runner(ev, ctx.dir, r.setup_steps(ctx)).run()
    infos = {}
    for f in sorted(os.listdir(os.path.join(ctx.dir, '.setup'))):
        if f.endswith('.json'): infos[f[:-5]] = json.load(open(os.path.join(ctx.dir, '.setup', f))).get('info')
    json.dump(dict(family=fam, psdz=os.path.abspath(ctx.psdz), steps=infos), open(os.path.join(ctx.dir, 'setup.json'), 'w'), indent=1)
    for w in version_warnings(r, infos) + version_notes(r, infos): ev.log(w)
    return r


def main(args):
    ev = Events(args.json); fam = args.family
    if fam not in READY:
        return ev.done(False, NOT_READY.get(fam, 'unknown family %r' % fam))
    try:
        r = setup_one(ev, args, fam)
        c = getattr(r, 'COMPANION', None)               # a family that shows another one's picture (hud-03: its cluster) sets that one up as well
        if c:
            ev.log('also setting up %s (%s), which draws the picture of this unit' % (c['family'], c.get('variant') or 'default variant'))
            setup_one(ev, args, c['family'], c.get('variant'))
    except steps.SetupError as e:
        return ev.done(False, str(e))
    except Exception as e:  # report, do not hide
        return ev.done(False, '%s: %s' % (type(e).__name__, e))
    return ev.done(True)
