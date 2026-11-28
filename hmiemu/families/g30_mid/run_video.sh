#!/bin/zsh
# run_video.sh [seconds] [clip] [messages...]: the G30 "IC MID Evo" graphics unit on QEMU plays one of its welcome/goodbye clips
# through the board's video unit. Developers only: the firmware's own HMI does not ask for a clip yet in this emulation (its
# welcome state needs inputs that are not known), so after 12 s the firmware's "set playlist" (00012024) and "video on" (00012092)
# are called through the debugger from the HMI thread (address 00144780). The pictures come from a store made once with ffmpeg
# (hmiemu/setup/vpu_frames.py 331a.bin vpu_frames.bin); the board's log (gss/q_log.txt) lists every decoded picture.
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; G=$W/g30-mid/gss; L=${1:-30}; CLIP=${2:-1}; shift; shift 2>/dev/null
[ -f $G/vpu_frames.bin ] || python3 $ROOT/hmiemu/setup/vpu_frames.py $G/331a.bin $G/vpu_frames.bin || exit 1
C=${CFG:-$G/cfg_ff.txt}; [ -f $C ] || python3 -c "print('ff'*197)" > $C
cat > $G/vid.py <<PY
import sys, time, struct
exec(open('$ROOT/hmiemu/run/qgdb.py').read().replace("if __name__ == '__main__':", 'if 0:'))
g = G(1234); HOOK = 0x144780
def setreg(n, v): g.cmd('P%x=%s' % (n, struct.pack('<I', v).hex()))
g.go(12); g.cmd('Z1,%x,2' % HOOK); stage = 0; t0 = time.time()
while time.time() - t0 < 20:
    r, hit = g.go(5)
    if not hit: continue
    v = g.regs()
    if v[15] != HOOK: continue
    if stage == 0:                    # playlist: the clip's number, then 0, below the stack
        saved = v[:]; p = v[13] - 0x200; g.cmd('M%x,6:%s' % (p, struct.pack('<HHH', $CLIP, 0, 0).hex()))
        setreg(0, p); setreg(14, HOOK | 1); setreg(15, 0x12024); stage = 1
    elif stage == 1: setreg(0, 1); setreg(14, HOOK | 1); setreg(15, 0x12092); stage = 2
    else:
        for n in range(15): setreg(n, saved[n])
        g.cmd('z1,%x,2' % HOOK); print('clip $CLIP asked for'); break
g.go($L - 14)
PY
(python3 $ROOT/hmiemu/run/minidig_link.py $G/link $L -r 2401:@$C +300 191b:01 1b64:01 1a02:01 "$@" > $G/link_log.txt 2>&1 &)
MINIDIG_VPUFRAMES=$G/vpu_frames.bin MINIDIG_VPULOG=1 LINK=link GPUTRACE=gv PY=$G/vid.py $ROOT/hmiemu/families/g30_mid/run_qemu.sh $L 2>&1 | grep "clip"
echo "pictures decoded: $(grep -c 'vpu: picture' $G/q_log.txt), not in the store: $(grep -c 'not in the store' $G/q_log.txt), end of stream: $(grep -c 'vpu: end of stream' $G/q_log.txt)"
