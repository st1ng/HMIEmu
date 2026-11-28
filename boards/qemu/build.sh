#!/bin/zsh
# build.sh [QEMU source dir]: adds the cluster boards in this directory to a QEMU source tree (default HMIEMU_QEMU_SRC, else
# $HMIEMU_WORK/tools/qemu: the QEMU 11.1.3 tarball from download.qemu.org unpacked) and builds qemu-system-arm in its build/ directory
# (the run scripts take $HMIEMU_WORK/tools/qemu/build/qemu-system-arm, or HMIEMU_QEMU). First time: configure runs with the
# ARM target only. Changes made to QEMU's own files: one line in hw/arm/meson.build, and hw/arm/fsl-imx6.c sets the private
# peripheral base register (CBAR) for one core too (the cluster's kernel checks it), and hw/watchdog/wdt_imx2.c resets when the
# software reset bit alone is cleared (QEMU wants both that and the WDOG_B bit cleared), and hw/timer/a9gtimer.c takes its count
# (minihalo: SABRELITE also selects ARM_V7M in hw/arm/Kconfig, for its Cortex-M4)
# rate from MINIDIG_GTIMER_HZ when set (QEMU has 100 MHz fixed; the G30 Mid kernel expects the i.MX6's 396 MHz).
ROOT=${HMIEMU_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}; W=${HMIEMU_WORK:-$HOME/.hmiemu}; Q=${1:-${HMIEMU_QEMU_SRC:-$W/tools/qemu}}
cp "$ROOT/boards/qemu/minidig.c" "$Q/hw/arm/minidig.c"
cp "$ROOT/boards/qemu/minikss.c" "$Q/hw/arm/minikss.c"
cp "$ROOT/boards/qemu/minijade.c" "$Q/hw/arm/minijade.c"
cp "$ROOT/boards/qemu/emerald.c" "$Q/hw/arm/emerald.c"
cp "$ROOT/boards/qemu/minihalo.c" "$Q/hw/arm/minihalo.c"
grep -q minikss.c "$Q/hw/arm/meson.build" || echo "arm_common_ss.add(when: 'CONFIG_SABRELITE', if_true: files('minikss.c'))" >> "$Q/hw/arm/meson.build"
grep -q emerald.c "$Q/hw/arm/meson.build" || echo "arm_common_ss.add(when: 'CONFIG_SABRELITE', if_true: files('emerald.c'))" >> "$Q/hw/arm/meson.build"
grep -q minijade.c "$Q/hw/arm/meson.build" || echo "arm_common_ss.add(when: 'CONFIG_SABRELITE', if_true: files('minijade.c'))" >> "$Q/hw/arm/meson.build"
grep -q minihalo.c "$Q/hw/arm/meson.build" || echo "arm_common_ss.add(when: 'CONFIG_SABRELITE', if_true: files('minihalo.c'))" >> "$Q/hw/arm/meson.build"
python3 - "$Q/hw/arm/Kconfig" <<'P'     # minihalo has a Cortex-M4 beside the A5
import sys
p=sys.argv[1]; s=open(p).read(); a="config SABRELITE\n    bool\n    default y\n    depends on TCG && ARM\n    select FSL_IMX6\n"
if a in s and "select ARM_V7M" not in s[s.index(a):s.index(a)+200]: open(p,'w').write(s.replace(a,a+"    select ARM_V7M\n",1))
P
grep -q minidig.c "$Q/hw/arm/meson.build" || echo "arm_common_ss.add(when: 'CONFIG_SABRELITE', if_true: files('minidig.c'))" >> "$Q/hw/arm/meson.build"
python3 - "$Q/target/arm/helper.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()                    # vectored interrupts (Cortex-R "VIC port"): the board's interrupt controller gives the handler address
if 'arm_vic_vector' not in s:
    a="""    take_aarch32_exception(env, new_mode, mask, offset, addr);
}"""
    assert a in s
    s=s.replace(a,"""    if (cs->exception_index == EXCP_IRQ && arm_vic_vector) {
        addr = arm_vic_vector();
    }
    take_aarch32_exception(env, new_mode, mask, offset, addr);
}""")
    a="static void arm_cpu_do_interrupt_aarch32(CPUState *cs)"
    assert a in s
    s=s.replace(a,"uint32_t (*arm_vic_vector)(void);\n"+a,1)
    open(p,'w').write(s)
P
python3 - "$Q/hw/arm/fsl-imx6.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()
if 'if (smp_cpus > 1) {\n            object_property_set_int(OBJECT(&s->cpu[i]), "reset-cbar"' in s:
    s=s.replace('if (smp_cpus > 1) {\n            object_property_set_int(OBJECT(&s->cpu[i]), "reset-cbar"','if (1) {\n            object_property_set_int(OBJECT(&s->cpu[i]), "reset-cbar"'); open(p,'w').write(s)
P
python3 - "$Q/hw/watchdog/wdt_imx2.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read(); a='if (!(value & (IMX2_WDT_WCR_WDA | IMX2_WDT_WCR_SRS)) ||'
if a in s: open(p,'w').write(s.replace(a,'if (!(value & IMX2_WDT_WCR_WDA) || !(value & IMX2_WDT_WCR_SRS) ||'))
P
python3 - "$Q/hw/timer/a9gtimer.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()                    # the global timer counts at MINIDIG_GTIMER_HZ if that is set (QEMU: 100 MHz)
if 'MINIDIG_GTIMER_HZ' not in s:
    s=s.replace("""    ret.new = s->ref_counter +
              (ret.now - s->cpu_ref_time) / a9_gtimer_get_conv(s);""","""    if (getenv("MINIDIG_GTIMER_HZ")) {
        ret.new = s->ref_counter + muldiv64(ret.now - s->cpu_ref_time, strtoull(getenv("MINIDIG_GTIMER_HZ"), NULL, 0),
                                            100000000ull * a9_gtimer_get_conv(s));
    } else {
        ret.new = s->ref_counter + (ret.now - s->cpu_ref_time) / a9_gtimer_get_conv(s);
    }""")
    s=s.replace("""        timer_mod(s->timer, update.now + next_cdiff * a9_gtimer_get_conv(s));""","""        timer_mod(s->timer, update.now + (getenv("MINIDIG_GTIMER_HZ") ?
                  muldiv64(next_cdiff, 100000000ull * a9_gtimer_get_conv(s), strtoull(getenv("MINIDIG_GTIMER_HZ"), NULL, 0)) + 1 :
                  next_cdiff * a9_gtimer_get_conv(s)));""")
    open(p,'w').write(s)
if 'MINIDIG_GTIMER_HZ")) { s->control' not in s:   # ... and is already counting after reset (a boot loader has started it)
    a=s.index('static void a9_gtimer_reset'); b=s.index('a9_gtimer_update(s, false);', a)
    s=s[:b]+'if (getenv("MINIDIG_GTIMER_HZ")) { s->control = 1; s->cpu_ref_time = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL); }\n    '+s[b:]
    open(p,'w').write(s)
P
# hw/timer/arm_mptimer.c: the private timer's tick (QEMU: 10 ns) from MINIDIG_PTIMER_NS when set (minihalo slows both cores' timers so that the
# emulated, slower cores keep their software timeouts; the A5's kernel ticks on the private timer).
python3 - "$Q/hw/timer/arm_mptimer.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()
if 'MINIDIG_PTIMER_NS' not in s:
    s=s.replace("""    return (((control >> 8) & 0xff) + 1) * 10;""","""    static int ns = -1; if (ns < 0) { ns = getenv("MINIDIG_PTIMER_NS") ? atoi(getenv("MINIDIG_PTIMER_NS")) : 10; if (ns <= 0) { ns = 10; } }
    return (((control >> 8) & 0xff) + 1) * ns;""")
    open(p,'w').write(s)
P
# target/arm/tcg/translate.c: STREX with the status register = the value register is "unpredictable" in the manual and
# undefined in QEMU; the Cortex-A9 carries it out, and the G30 Mid's INTEGRITY kernel uses it (400CDC4A: strex r0, r0, [r1]).
python3 - "$Q/target/arm/tcg/translate.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()
if "|| a->rd == a->rn || a->rd == a->rt\n" in s:
    s=s.replace("|| a->rd == a->rn || a->rd == a->rt\n","|| a->rd == a->rn\n",1); open(p,'w').write(s)
P
# hw/timer/arm_mptimer.c: with EMERALD_LOADCLR set (the emerald board sets it) a write to the private timer's load register clears the event
# flag. The Emerald kernel never writes the status register, and without this its timer interrupt (id 29) stays asserted for ever.
python3 - "$Q/hw/timer/arm_mptimer.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()
a="        ptimer_set_limit(tb->timer, value, 1);\n        timerblock_run(tb->timer, control, value);"
if 'EMERALD_LOADCLR' not in s and a in s:
    s=s.replace(a,'        if (getenv("EMERALD_LOADCLR")) { tb->status = 0; timerblock_update_irq(tb); }\n'+a,1); open(p,'w').write(s)
P
# hw/intc/arm_gic*.c: with EMERALD_PPIEDGE set (the emerald board sets it) interrupt 29 (the Cortex-A9 private timer, rising-edge sensitive on
# the real chip, ARM DDI 0407) is edge-triggered and stays so. As a level QEMU's GIC delivers it again and again while the timer's event flag is
# set; the Emerald kernel's interrupt loop then never ends (seen as a stall of the graphics unit after tens of seconds).
python3 - "$Q/hw/intc/arm_gic_common.c" "$Q/hw/intc/arm_gic.c" <<'P'
import sys
p=sys.argv[1]; s=open(p).read()
a="        GIC_DIST_SET_EDGE_TRIGGER(i);\n    }\n"
if 'EMERALD_PPIEDGE' not in s and a in s:
    s=s.replace(a,a+'    if (getenv("EMERALD_PPIEDGE")) { GIC_DIST_SET_EDGE_TRIGGER(29); }\n',1); open(p,'w').write(s)
p=sys.argv[2]; s=open(p).read()
a="                GIC_DIST_CLEAR_EDGE_TRIGGER(irq + i);\n"
if 'EMERALD_PPIEDGE' not in s and a in s:
    s=s.replace(a,'                if (!(irq + i == 29 && getenv("EMERALD_PPIEDGE"))) { GIC_DIST_CLEAR_EDGE_TRIGGER(irq + i); }\n',1); open(p,'w').write(s)
P
mkdir -p "$Q/build"; cd "$Q/build"
[ -f build.ninja ] || ../configure --target-list=arm-softmmu --disable-docs --disable-werror --disable-cocoa --disable-sdl --disable-gtk --disable-vnc --disable-tools --disable-guest-agent --disable-capstone > configure.log 2>&1
ninja 2>&1 | grep -E "error|warning: unused|FAILED|ninja:" | head -40
ls -la qemu-system-arm
