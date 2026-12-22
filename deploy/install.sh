#!/bin/sh
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
base=/usr/local/lib/x230-kiosk
hook=/etc/profile.d/zz-x230-kiosk.sh
tab=/etc/inittab
fail() { echo "X230: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || fail 'Run on the X230 as root.'
[ -f /etc/gentoo-release ] && [ -f "$tab" ] && [ ! -L "$tab" ] &&
    [ "$(cat /proc/1/comm)" = init ] || fail 'Expected Gentoo with SysVinit and OpenRC.'
cd "$(dirname "$0")"

rule=/etc/sudoers.d/x230-kiosk-power
policy='dev ALL=(root) NOPASSWD: /sbin/shutdown -h -P now, /sbin/shutdown -r now'
check_rule() {
    if [ -L "$rule" ] || { [ -e "$rule" ] && [ "$(cat "$rule")" != "$policy" ]; }; then
        fail "Refusing to change an unrelated file: $rule"
    fi
}

disable_power() {
    check_rule
    rm -f "$rule" "$base/power.py"
}

enable_power() {
    [ -x "$base/kiosk.py" ] && [ "$(id -u dev)" -gt 0 ] ||
        fail 'Install the dev kiosk first.'
    [ -x /usr/bin/sudo ] && command -v visudo >/dev/null ||
        fail 'Install app-admin/sudo first.'
    [ -x /sbin/shutdown ] || fail 'Missing SysVinit shutdown.'
    grep -Eq '^[[:space:]]*[@#]includedir[[:space:]]+/etc/sudoers.d/?[[:space:]]*$' /etc/sudoers ||
        fail 'Check the /etc/sudoers.d includedir with visudo.'
    [ -f power.py ] || fail 'Use the updated setup archive.'
    check_rule
    [ -d /etc/sudoers.d ] || install -d -m750 /etc/sudoers.d
    visudo -cq || fail 'Fix the existing sudoers configuration first.'
    tmp=$(mktemp /etc/sudoers.d/.x230-power.XXXXXXXX)
    trap 'rm -f "$tmp"' EXIT
    printf '%s\n' "$policy" > "$tmp"
    chmod 440 "$tmp"
    visudo -cqf "$tmp" || fail 'Invalid X230 sudoers rule.'
    if [ "$(pwd -P)" != "$base" ]; then
        install -m644 session.py "$base/"
        install -m644 power.py "$base/power.py"
        install -m755 install.sh "$base/install.sh"
    fi
    mv -f "$tmp" "$rule"
    echo 'Power menu enabled. Start a fresh dev session on tty1.'
}

case ${1:-install} in
    updates)
        [ -x "$base/kiosk.py" ] && [ -f "$base/server.crt" ] && [ -f "$base/feed" ] ||
            fail 'Install the dev kiosk first.'
        python3 -I kiosk.py check
        install -m644 session.py home.zip "$base/"
        install -m755 kiosk.py install.sh "$base/"
        echo 'Update menu enabled. Start a fresh dev session on tty1.'
        exit 0
        ;;
    power) enable_power; exit 0 ;;
    disable-power)
        disable_power
        echo 'Power menu disabled.'
        exit 0
        ;;
esac

# Only rewrite the getty prefix. Preserve options, runlevels and other consoles.
tmp=$(mktemp /etc/.x230-inittab.XXXXXXXX)
trap 'rm -f "$tmp"' EXIT
cp -p "$tab" "$tmp"
case ${1:-install} in
    disable)
        sed "s|:respawn:$base/tty1 |:respawn:|" "$tab" > "$tmp"
        if [ -f "$base/power.py" ]; then disable_power; fi
        mv -f "$tmp" "$tab"
        rm -f "$hook"
        echo "Automatic login disabled. Reboot to return to the console."
        exit 0
        ;;
    install) ;;
    *) fail 'Usage: install.sh [disable|updates|power|disable-power]' ;;
esac

for tool in python3 cage dbus-run-session rc-update; do
    command -v "$tool" >/dev/null || fail "Missing $tool"
done
command -v google-chrome-stable >/dev/null || command -v google-chrome >/dev/null ||
    command -v chromium >/dev/null || fail 'Missing Chrome.'
[ "$(id -u dev)" -gt 0 ] && getent passwd dev | grep -q '/bash$' ||
    fail 'Expected a regular dev user with Bash.'
id -nG dev | tr ' ' '\n' | grep -qx seat || fail 'Run usermod -aG seat dev first.'
grep -q '/etc/profile.d/' /etc/profile || fail 'Check /etc/profile for profile.d support.'
[ -x /etc/init.d/seatd ] || fail 'Missing seatd service.'
grep -Eq '^[^:#]+:[0-9]*3[0-9]*:respawn:/(usr/)?s?bin/agetty (--noclear )?([0-9]+ )?tty2( linux)?$' "$tab" ||
    fail 'Keep a recovery console on tty2.'
pattern='^([^:#]+:[0-9]*3[0-9]*:respawn:)(/(usr/)?s?bin/agetty (--noclear )?([0-9]+ )?tty1( linux)?)$'
sed "s|:respawn:$base/tty1 |:respawn:|" "$tab" > "$tmp"
[ "$(grep -Ec "$pattern" "$tmp")" = 1 ] || fail 'Unexpected tty1 entry. Check /etc/inittab.'
getty=$(sed -En "s@$pattern@\\2@p" "$tmp")
[ -x "${getty%% *}" ] || fail 'Cannot find agetty.'
sed -Ei "s@$pattern@\\1$base/tty1 \\2@" "$tmp"
if [ -e "$hook" ] && ! grep -Fq "$base/kiosk.py" "$hook"; then
    fail "Already exists: $hook"
fi
python3 -I kiosk.py check
install -d -m755 "$base"
if [ ! -e "$base/inittab.original" ]; then
    cp -p "$tab" "$base/inittab.original"
fi
install -m644 session.py home.zip server.crt "$base/"
install -m755 tty1 kiosk.py install.sh "$base/"
install -m640 -g "$(id -gn dev)" feed "$base/"
rc-update add seatd default
install -Dm644 profile.sh "$hook"
mv -f "$tmp" "$tab"
echo "Ready. Reboot for dev on tty1. Ctrl+Alt+F2 opens the recovery console."
