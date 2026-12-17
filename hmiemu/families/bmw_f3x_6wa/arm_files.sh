# Sourced by the 6WA runners. Prefer setup output over unpacked unit names.
GFXBASE=10240000
case "${VARIANT:-}" in
    ct-m-01-no-hud) GFXBASE=101C0000; ARMBIN=110b.bin; GFXBIN=1117.bin ;;
    ct-m-02) ARMBIN=25a6.bin; GFXBIN=25a8.bin ;;
    *) ARMBIN=110c.bin; GFXBIN=1118.bin ;;
esac
if [ -f "$F/arm.bin" ]; then ARMBIN=arm.bin; GFXBIN=gfx.bin; fi
