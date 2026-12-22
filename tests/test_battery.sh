#!/bin/bash
# Run the real launcher as an unprivileged user with mock ACPI devices and Chrome.
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
mkdir -p "$d"/{home,devices/{BAT0,BAT1,mouse},bin}
for pack in "$d"/devices/*; do echo Battery > "$pack/type"; done
echo 0 > "$d/devices/BAT0/present"
echo 99 > "$d/devices/BAT0/capacity"
echo 1 > "$d/devices/BAT1/present"
echo 32 > "$d/devices/BAT1/capacity"
echo Charging > "$d/devices/BAT1/status"
echo 85 > "$d/devices/mouse/capacity"
echo Discharging > "$d/devices/mouse/status"
cat > "$d/bin/dbus-run-session" <<'MOCK'
#!/bin/bash
set -eu
meter="$HOME/.local/share/x230-kiosk/battery-status.js"
pack=/sys/class/power_supply/BAT1
expect() {
    for _ in {1..125}; do
        if grep -qF "$1" "$meter" 2>/dev/null; then echo "$1"; return; fi
        sleep .1
    done
    echo "Missing reading $1" >&2
    exit 1
}
expect '[32, "charging"]'
test "$(stat -c %a "$meter")" = 600
echo 0 > "$pack/capacity"
echo Discharging > "$pack/status"
expect '[0, "discharging"]'
echo 100 > "$pack/capacity"
echo Full > "$pack/status"
expect '[100, "full"]'
echo 101 > "$pack/capacity"
expect '[null, "unknown"]'
echo 54 > "$pack/capacity"
rm "$pack/status"
expect '[54, "unknown"]'
echo 0 > "$pack/present"
expect '[null, "unknown"]'
MOCK
chmod +x "$d/bin/dbus-run-session"
ln -s /usr/bin/true "$d/bin/cage"
ln -s /usr/bin/true "$d/bin/google-chrome-stable"
bwrap --unshare-all --die-with-parent --dev /dev --proc /proc --tmpfs /tmp \
    --ro-bind /usr/bin /usr/bin --ro-bind /usr/lib /usr/lib --symlink usr/bin /bin \
    --symlink usr/lib /lib --symlink usr/lib /lib64 --ro-bind "$d/bin" /tools \
    --setenv HOME /home/dev --setenv PATH /tools:/usr/bin --unsetenv XDG_DATA_HOME --unsetenv XDG_RUNTIME_DIR \
    --bind "$d/home" /home/dev --bind "$d/devices" /sys/class/power_supply \
    --ro-bind "$PWD" /home/dev/.local/share/x230-kiosk/current \
    /home/dev/.local/share/x230-kiosk/current/start-kiosk.sh
test ! -e "$d/home/.local/share/x230-kiosk/battery-status.js"
