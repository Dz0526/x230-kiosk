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

install_updates() {
    [ -x "$base/kiosk.py" ] && [ -f "$base/server.crt" ] && [ -f "$base/feed" ] ||
        fail 'Install the dev kiosk first.'
    python3 -I kiosk.py check
    install -m644 session.py home.zip "$base/"
    if [ -f "$base/power.py" ]; then install -m644 power.py "$base/"; fi
    if [ -f "$base/brightness.py" ]; then install -m644 brightness.py "$base/"; fi
    install -m755 kiosk.py install.sh "$base/"
    echo 'Update menu enabled. Start a fresh dev session on tty1.'
}

package_rule() {
    path=/etc/portage/$1/$3
    if [ -L "$path" ] || { [ -e "$path" ] && [ "$(cat "$path")" != "$2" ]; }; then
        fail "Refusing to change an unrelated file: $path"
    fi
    if [ ! -e "$path" ]; then
        mkdir -p "/etc/portage/$1"
        echo "Adding $path ($2)"
        printf '%s\n' "$2" > "$path"
    fi
}

enable_terminal() {
    [ -f terminal.py ] || fail 'Use the new setup archive.'
    [ -x "$base/kiosk.py" ] && [ -f "$base/server.crt" ] && [ -f "$base/feed" ] ||
        fail 'Install the dev kiosk first.'
    if ! command -v ttyd >/dev/null || ! command -v tmux >/dev/null; then
        command -v emerge >/dev/null || fail 'Portage is required to install ttyd and tmux.'
        if ! command -v ttyd >/dev/null; then
            package_rule package.accept_keywords 'www-apps/ttyd ~amd64' x230-terminal
            package_rule package.use 'net-libs/libwebsockets libuv ssl' x230-terminal
        fi
        emerge --ask --getbinpkg www-apps/ttyd app-misc/tmux
    fi
    command -v ttyd >/dev/null && command -v tmux >/dev/null ||
        fail 'Install www-apps/ttyd and app-misc/tmux first.'
    install_updates
    install -m644 terminal.py "$base/"
    echo 'Terminal enabled. Start a fresh dev session on tty1.'
}

disable_terminal() {
    rm -f "$base/terminal.py"
    echo 'Terminal disabled. End the current dev session to stop the service.'
}

helper=/usr/local/sbin/x230-os
kernel=/usr/local/bin/x230-kernel
tlp_config=/etc/tlp.d/50-x230-kiosk.conf
system_rule=/etc/sudoers.d/x230-kiosk-system
system_policy="dev ALL=(root) NOPASSWD: $helper start, $helper performance, $helper balanced, $helper power-saver, $helper limit, $helper full, $helper check"
check_system() {
    if [ -L "$system_rule" ] || { [ -e "$system_rule" ] && [ "$(cat "$system_rule")" != "$system_policy" ]; }; then
        fail "Refusing to change an unrelated file: $system_rule"
    fi
    for path in "$helper" "$kernel" "$tlp_config"; do
        if [ -L "$path" ] || { [ -e "$path" ] && ! cmp -s "$base/${path##*/}" "$path"; }; then
            fail "Refusing to change an unrelated file: $path"
        fi
    done
}

enable_system() {
    [ -f system_info.py ] && [ -f maintenance.py ] && [ -f x230-kernel ] && [ -f 50-x230-kiosk.conf ] ||
        fail 'Use the updated setup archive.'
    [ -x "$base/kiosk.py" ] && [ "$(id -u dev)" -gt 0 ] || fail 'Install the dev kiosk first.'
    check_system
    for service in power-profiles-daemon tuned laptop-mode; do
        if [ -L "/etc/runlevels/default/$service" ] || rc-service "$service" status >/dev/null 2>&1; then
            fail "Check the conflicting power manager first: $service"
        fi
    done
    if [ ! -x /usr/bin/sudo ] || ! command -v visudo >/dev/null; then
        emerge --ask --getbinpkg app-admin/sudo
    fi
    grep -Eq '^[[:space:]]*[@#]includedir[[:space:]]+/etc/sudoers.d/?[[:space:]]*$' /etc/sudoers ||
        fail 'Check the /etc/sudoers.d includedir with visudo.'
    visudo -cq || fail 'Fix the existing sudoers configuration first.'
    setup_tlp=no
    if [ -f "$base/50-x230-kiosk.conf" ]; then setup_tlp=yes; fi
    if ! portageq has_version / '>=sys-power/tlp-1.9'; then
        if [ ! -x /usr/sbin/tlp ]; then
            package_rule package.use 'sys-power/tlp -ppd -rdw' x230-system
            setup_tlp=yes
        fi
        emerge --ask --getbinpkg '>=sys-power/tlp-1.9'
    fi
    [ -x /etc/init.d/tlp ] && [ -x /usr/sbin/tlp ] && command -v tlp-stat >/dev/null &&
        portageq has_version / '>=sys-power/tlp-1.9' || fail 'Install TLP 1.9+ with OpenRC.'
    [ -d /etc/sudoers.d ] || install -d -m750 /etc/sudoers.d
    tmp=$(mktemp /etc/sudoers.d/.x230-system.XXXXXXXX)
    trap 'rm -f "$tmp"' EXIT
    printf '%s\n' "$system_policy" > "$tmp"
    chmod 440 "$tmp"
    visudo -cqf "$tmp" || fail 'Invalid X230 sudoers rule.'
    install_updates
    if [ "$setup_tlp" = yes ]; then
        install -m644 50-x230-kiosk.conf "$base/"
        install -Dm644 50-x230-kiosk.conf "$tlp_config"
    else
        echo 'Existing TLP profiles kept.'
    fi
    if ! rc-service tlp status >/dev/null 2>&1; then rc-service tlp start; fi
    if [ ! -L /etc/runlevels/default/tlp ]; then
        rc-update add tlp default
        touch "$base/tlp-enabled"
    fi
    install -Dm755 maintenance.py "$helper"
    install -Dm755 x230-kernel "$kernel"
    install -m644 maintenance.py "$base/x230-os"
    install -m644 x230-kernel system_info.py "$base/"
    mv -f "$tmp" "$system_rule"
    echo 'System controls enabled. Start a fresh dev session on tty1.'
}

disable_system() {
    check_system
    if [ -f "$base/50-x230-kiosk.conf" ]; then
        rm -f "$tlp_config" "$base/50-x230-kiosk.conf"
    fi
    rm -f "$system_rule" "$helper" "$kernel" "$base/system_info.py" "$base/x230-os" "$base/x230-kernel"
    if [ -f "$base/tlp-enabled" ]; then
        if [ -L /etc/runlevels/default/tlp ]; then rc-update del tlp default; fi
        rm -f "$base/tlp-enabled"
    fi
    echo 'System controls disabled. Reboot to finish. TLP remains installed.'
}

backlight=99-x230-kiosk-brightness.rules
udev_rule=/etc/udev/rules.d/$backlight
check_backlight_rule() {
    if [ -L "$udev_rule" ] || { [ -e "$udev_rule" ] && ! cmp -s "$1" "$udev_rule"; }; then
        fail "Refusing to change an unrelated file: $udev_rule"
    fi
}

enable_brightness() {
    [ -f brightness.py ] && [ -f "$backlight" ] || fail 'Use the new setup archive.'
    [ "$(id -u dev)" -gt 0 ] && [ -x /bin/chown ] || fail 'Check dev and /bin/chown.'
    check_backlight_rule "$backlight"
    install_updates
    install -m644 brightness.py "$backlight" "$base/"
    install -Dm644 "$backlight" "$udev_rule"
    echo 'Brightness enabled. Reboot to apply the backlight permissions.'
}

disable_brightness() {
    check_backlight_rule "$base/$backlight"
    rm -f "$udev_rule" "$base/brightness.py" "$base/$backlight"
    echo 'Brightness disabled. Reboot to reset the backlight permissions.'
}

lid_service=/etc/init.d/x230-lid
check_lid_service() {
    if [ -L "$lid_service" ] || { [ -e "$lid_service" ] && ! cmp -s "$base/x230-lid" "$lid_service"; }; then
        fail "Refusing to change an unrelated file: $lid_service"
    fi
}

enable_lid() {
    [ -x "$base/kiosk.py" ] || fail 'Install the dev kiosk first.'
    [ -f lid.py ] && [ -f x230-lid ] || fail 'Use the new setup archive.'
    check_lid_service
    # Check the actual sensor and available sleep modes before changing OpenRC.
    /usr/bin/python3 -I -B lid.py --check
    if [ -e "$lid_service" ] && rc-service x230-lid status >/dev/null 2>&1; then
        rc-service x230-lid stop
    fi
    if [ "$(pwd -P)" != "$base" ]; then
        install -m644 lid.py x230-lid "$base/"
        install -m755 install.sh "$base/"
    fi
    install -m755 "$base/x230-lid" "$lid_service"
    rc-service x230-lid start
    if [ ! -L /etc/runlevels/default/x230-lid ]; then rc-update add x230-lid default; fi
    echo 'Lid suspend enabled. No reboot needed.'
}

disable_lid() {
    check_lid_service
    if [ -e "$lid_service" ]; then
        if rc-service x230-lid status >/dev/null 2>&1; then rc-service x230-lid stop; fi
        if [ -L /etc/runlevels/default/x230-lid ]; then rc-update del x230-lid default; fi
    fi
    rm -f "$lid_service" "$base/lid.py" "$base/x230-lid"
    echo 'Lid suspend disabled.'
}

enable_desktop() {
    [ -x "$base/kiosk.py" ] && [ "$(id -u dev)" -gt 0 ] || fail 'Install the dev kiosk first.'
    case "$(LC_ALL=C passwd -S dev | awk '{print $2}')" in
        P|PS) ;;
        *) fail 'Set and test the dev password on tty2 first: passwd dev' ;;
    esac
    if [ "$(pwd -P)" != "$base" ]; then
        if [ -e "$base/device-enabled" ]; then
            for file in kiosk.py session.py install.sh; do
                cmp -s "$file" "$base/$file" || fail 'Receive the signed device update and reboot first.'
            done
        else
            install_updates
            if [ -f "$base/lid.py" ]; then install -m644 lid.py "$base/"; fi
        fi
    fi
    if [ -e "$base/lid.py" ]; then
        grep -q 'lock_session' "$base/lid.py" || fail 'Update the lid service before enabling desktop mode.'
    fi
    command -v nmcli >/dev/null && command -v nmtui >/dev/null || fail 'Install NetworkManager with nmtui first.'
    if ! command -v sway >/dev/null || ! command -v swaylock >/dev/null ||
       ! command -v foot >/dev/null || ! command -v amixer >/dev/null || [ ! -f /etc/pam.d/swaylock ]; then
        # Gentoo moved foot to gui-terms in 4Q-2026. Older local trees
        # still need the previous category until their next sync.
        foot_atom=gui-terms/foot
        if repo=$(portageq get_repo_path / gentoo) &&
           [ ! -f "$repo/$foot_atom/Manifest" ] && [ -f "$repo/gui-apps/foot/Manifest" ]; then
            foot_atom=gui-apps/foot
        fi
        emerge --ask --getbinpkg gui-wm/sway '>=gui-apps/swaylock-1.8[pam]' "$foot_atom" media-sound/alsa-utils
    fi
    for tool in sway swaymsg swaylock foot amixer; do
        command -v "$tool" >/dev/null || fail "Missing $tool"
    done
    [ -s /etc/pam.d/swaylock ] && swaylock --help 2>&1 | grep -q -- '--ready-fd' ||
        fail 'Install swaylock with PAM and --ready-fd support.'
    touch "$base/desktop-enabled"
    echo 'Desktop enabled. Reboot and test Super+L before relying on lid lock.'
    [ -e "$base/lid.py" ] || echo 'Lid suspend not installed. Manual lock only.'
}

android_check() {
    echo 'Waydroid readiness (no changes)'
    uname -rm
    for path in "$base/desktop-enabled" /usr/bin/waydroid /etc/init.d/waydroid /var/lib/waydroid/waydroid.cfg; do
        if [ -e "$path" ]; then echo "OK $path"; else echo "Missing $path"; fi
    done
    if [ -r /proc/config.gz ]; then
        zcat /proc/config.gz | grep -E 'CONFIG_(ANDROID_BINDER_IPC|ANDROID_BINDERFS|MEMFD_CREATE|NF_TABLES|PSI)(=| )' || :
    elif [ -r "/boot/config-$(uname -r)" ]; then
        grep -E 'CONFIG_(ANDROID_BINDER_IPC|ANDROID_BINDERFS|MEMFD_CREATE|NF_TABLES|PSI)(=| )' "/boot/config-$(uname -r)" || :
    else
        echo 'Kernel configuration unavailable. Check CONFIG_ANDROID_BINDER_IPC, ANDROID_BINDERFS and MEMFD_CREATE.'
    fi
    if grep -qw binder /proc/filesystems || modprobe -n binder_linux >/dev/null 2>&1; then
        echo 'Binder built in or module available'
    else
        echo 'Binder not detected'
    fi
    df -h /var
}

enable_android() {
    [ -f "$base/desktop-enabled" ] || fail 'Enable desktop mode first.'
    grep -qw binder /proc/filesystems || modprobe -n binder_linux >/dev/null 2>&1 ||
        fail 'Binder unavailable. Run install.sh android-check and verify the running kernel.'
    if [ ! -x /usr/bin/waydroid ]; then
        [ -d /var/db/repos/guru/app-containers/waydroid ] ||
            fail 'Check that GURU provides app-containers/waydroid on this machine.'
        package_rule package.accept_keywords 'app-containers/waydroid ~amd64' x230-waydroid
        # Keep the single-line rule from earlier attempts intact. Only the
        # released GURU bindings and their two libraries need testing keywords.
        package_rule package.accept_keywords 'dev-python/gbinder::guru ~amd64
dev-libs/gbinder::guru ~amd64
dev-libs/libglibutil::guru ~amd64' x230-waydroid-deps
        # GTK needs Wayland and LXC links against the static libcap on amd64.
        package_rule package.use 'x11-libs/gtk+:3 introspection wayland
sys-libs/libcap static-libs' x230-waydroid
        # The minimal OpenRC profile resolves Waydroid's audio dependency
        # through PulseAudio. Leave existing sound servers alone.
        if ! portageq has_version / 'media-video/pipewire[sound-server]' &&
           ! portageq has_version / media-sound/pulseaudio-daemon; then
            package_rule package.use 'media-libs/libpulse X
media-plugins/alsa-plugins pulseaudio' x230-waydroid-audio
        fi
        emerge --ask --getbinpkg app-containers/waydroid
    fi
    [ -x /etc/init.d/waydroid ] || fail 'Missing the Waydroid OpenRC service.'
    if [ ! -s /var/lib/waydroid/waydroid.cfg ]; then waydroid init -s VANILLA; fi
    if ! rc-service waydroid status >/dev/null 2>&1; then rc-service waydroid start; fi
    if [ ! -L /etc/runlevels/default/waydroid ]; then
        rc-update add waydroid default
        touch "$base/waydroid-enabled"
    fi
    echo 'Waydroid service ready. Open Android from Quick Settings.'
}

disable_android() {
    if [ -f "$base/waydroid-enabled" ]; then
        if [ -L /etc/runlevels/default/waydroid ]; then rc-update del waydroid default; fi
        rm -f "$base/waydroid-enabled"
    fi
    echo 'Kept Android data and packages. Reboot to finish.'
}

device_state=/var/lib/x230-device
device_tool=/usr/local/sbin/x230-device
device_service=/etc/init.d/x230-device
check_device_files() {
    for dest in "$device_tool" "$device_service"; do
        original=$base/device.py
        if [ "$dest" = "$device_service" ]; then original=$base/x230-device; fi
        if [ -L "$dest" ] || { [ -e "$dest" ] && ! cmp -s "$original" "$dest"; }; then
            fail "Refusing to change an unrelated file: $dest"
        fi
    done
}

enable_auto() {
    [ -x "$base/kiosk.py" ] && [ -f "$base/feed" ] && [ -f "$base/server.crt" ] &&
        [ "$(id -u dev)" -gt 0 ] || fail 'Install the dev kiosk first.'
    [ -f device.py ] && [ -f device.bin ] && [ -f device.pub ] && [ -f x230-device ] ||
        fail 'Download a new setup archive.'
    [ -x /usr/bin/openssl ] || fail 'Install dev-libs/openssl first.'
    cmp -s server.crt "$base/server.crt" && cmp -s feed "$base/feed" ||
        fail 'Use the current home publisher.'
    check_device_files
    if [ -e "$base/device.pub" ] && ! cmp -s "$base/device.pub" device.pub; then
        fail 'Device signing key differs. Restore the original publisher key.'
    fi
    [ ! -L "$device_state" ] && [ ! -L "$device_state/inbox" ] || fail 'Invalid device state directory.'
    install -d -m755 -o root -g root "$device_state"
    install -d -m700 -o dev -g "$(id -gn dev)" "$device_state/inbox"
    install -m644 device.pub device.py x230-device "$base/"
    install -Dm755 device.py "$device_tool"
    if [ ! -f "$base/session.py" ]; then install -m644 session.py "$base/"; fi
    "$device_tool" enroll < device.bin
    install -m755 x230-device "$device_service"
    if [ ! -L /etc/runlevels/default/x230-device ]; then rc-update add x230-device default; fi
    touch "$base/device-enabled"
    echo 'Device updates enabled. Save your work and reboot once.'
}

disable_auto() {
    check_device_files
    if [ -L /etc/runlevels/default/x230-device ]; then rc-update del x230-device default; fi
    rm -f "$base/device-enabled" "$device_service" "$device_tool"
    echo 'Device updates disabled. The pinned public key and recovery files were kept.'
}

case ${1:-install} in
    desktop) enable_desktop; exit 0 ;;
    disable-desktop) rm -f "$base/desktop-enabled"; echo 'Reboot to use Cage without screen locking.'; exit 0 ;;
    android-check) android_check; exit 0 ;;
    android) enable_android; exit 0 ;;
    disable-android) disable_android; exit 0 ;;
    auto) enable_auto; exit 0 ;;
    disable-auto) disable_auto; exit 0 ;;
    system) enable_system; exit 0 ;;
    disable-system) disable_system; exit 0 ;;
    terminal) enable_terminal; exit 0 ;;
    disable-terminal) disable_terminal; exit 0 ;;
    lid) enable_lid; exit 0 ;;
    disable-lid) disable_lid; exit 0 ;;
    updates) install_updates; exit 0 ;;
    brightness) enable_brightness; exit 0 ;;
    disable-brightness) disable_brightness; exit 0 ;;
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
        rm -f "$base/desktop-enabled"
        if [ -f "$base/waydroid-enabled" ]; then disable_android; fi
        if [ -f "$base/device-enabled" ]; then disable_auto; fi
        if [ -f "$base/system_info.py" ]; then disable_system; fi
        if [ -f "$base/terminal.py" ]; then disable_terminal; fi
        if [ -f "$base/lid.py" ]; then disable_lid; fi
        if [ -f "$base/brightness.py" ]; then disable_brightness; fi
        if [ -f "$base/power.py" ]; then disable_power; fi
        mv -f "$tmp" "$tab"
        rm -f "$hook"
        echo "Automatic login disabled. Reboot to return to the console."
        exit 0
        ;;
    install) ;;
    *) fail 'Usage: install.sh [disable|desktop|disable-desktop|android-check|android|disable-android|auto|disable-auto|updates|system|disable-system|terminal|disable-terminal|lid|disable-lid|brightness|disable-brightness|power|disable-power]' ;;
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
