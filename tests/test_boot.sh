#!/bin/bash
# Exercise the unmodified installer in a disposable filesystem on Omarchy.
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
mkdir "$d/repo"
cp -R deploy assets index.html start-kiosk.sh "$d/repo/"
git -C "$d/repo" init -qb main
git -C "$d/repo" add .
git -C "$d/repo" -c user.email=test@example.com -c user.name=test -c commit.gpgsign=false commit -qm test
HOME="$d" python3 -EsB "$d/repo/deploy/desktop.py" init 127.0.0.1/8 >/dev/null
tar -xzf "$d/.local/share/x230-publisher/setup.tgz" -C "$d"
mkdir -p "$d/etc"/{profile.d,init.d}
mkdir "$d/etc/sudoers.d"
printf '%s\n' 'root ALL=(ALL) ALL' '@includedir /etc/sudoers.d' > "$d/etc/sudoers"
chmod 440 "$d/etc/sudoers"
echo init > "$d/init"
echo 'Gentoo Base System release 2.18' > "$d/etc/gentoo-release"
echo 'for sh in /etc/profile.d/*.sh; do . "$sh"; done' > "$d/etc/profile"
printf 'root:x:0:0::/root:/bin/bash\ndev:x:1001:0::/home/dev:/bin/bash\n' > "$d/etc/passwd"
printf 'root:x:0:\nseat:x:10:dev\n' > "$d/etc/group"
cp /usr/bin/true "$d/etc/init.d/seatd"
cat > "$d/rc-service" <<'SERVICE'
#!/bin/sh
set -eu
if [ "$1" = waydroid ]; then test "$2" = start; exit; fi
if [ "$1" = tlp ]; then
    case "$2" in
        status) test -f /run/tlp-started ;;
        start) test -x /etc/init.d/tlp && touch /run/tlp-started ;;
        *) exit 1 ;;
    esac
    exit 0
fi
[ "$1" = x230-lid ]
case "$2" in
    status) test -f /run/lid-started ;;
    start) test -x /etc/init.d/x230-lid && touch /run/lid-started ;;
    stop) rm /run/lid-started ;;
    *) exit 1 ;;
esac
SERVICE
cat > "$d/rc-update" <<'UPDATE'
#!/bin/sh
set -eu
[ "$2" != seatd ] || exit 0
{ [ "$2" = x230-lid ] || [ "$2" = tlp ] || [ "$2" = x230-device ] || [ "$2" = waydroid ]; } && [ "$3" = default ] || exit 1
mkdir -p /etc/runlevels/default
case "$1" in
    add) ln -sf "/etc/init.d/$2" "/etc/runlevels/default/$2" ;;
    del) rm "/etc/runlevels/default/$2" ;;
    *) exit 1 ;;
esac
UPDATE
chmod +x "$d"/rc-*
cat > "$d/emerge" <<'EMERGE'
#!/bin/sh
set -eu
if [ "${3:-}" = gui-wm/sway ]; then
    test "$#" = 6
    test "$1 $2" = '--ask --getbinpkg'
    test "$4" = '>=gui-apps/swaylock-1.8[pam]'
    test "$6" = media-sound/alsa-utils
    test -f "/tmp/gentoo/$5/Manifest"
    echo "$5" > /tmp/foot-atom
    echo test > /etc/pam.d/swaylock
    exit 0
fi
if [ "$*" = '--ask --getbinpkg app-containers/waydroid' ]; then
    cd /etc/portage
    test "$(cat package.accept_keywords/x230-waydroid)" = 'app-containers/waydroid ~amd64'
    test "$(cat package.accept_keywords/x230-waydroid-deps)" = 'dev-python/gbinder::guru ~amd64
dev-libs/gbinder::guru ~amd64
dev-libs/libglibutil::guru ~amd64'
    grep -Fx 'x11-libs/gtk+:3 introspection wayland' package.use/x230-waydroid
    grep -Fx 'sys-libs/libcap static-libs' package.use/x230-waydroid
    if [ -e /run/pipewire ]; then
        test ! -e package.use/x230-waydroid-audio
    else
        grep -Fx 'media-libs/libpulse X' package.use/x230-waydroid-audio
        grep -Fx 'media-plugins/alsa-plugins pulseaudio' package.use/x230-waydroid-audio
    fi
    ln -sf /bin/true /etc/init.d/waydroid
    printf '#!/bin/sh\ntest "$*" = "init -s VANILLA" && touch /run/waydroid-init\n' > /usr/sbin/waydroid
    chmod +x /usr/sbin/waydroid
    exit 0
fi
if [ "$*" = '--ask --getbinpkg >=sys-power/tlp-1.9' ]; then
    grep -Fx 'sys-power/tlp -ppd -rdw' /etc/portage/package.use/x230-system
    ln -s /bin/true /usr/sbin/tlp
    ln -s /bin/true /etc/init.d/tlp
    exit 0
fi
test "$*" = '--ask --getbinpkg www-apps/ttyd app-misc/tmux'
grep -Fx 'www-apps/ttyd ~amd64' /etc/portage/package.accept_keywords/x230-terminal
grep -Fx 'net-libs/libwebsockets libuv ssl' /etc/portage/package.use/x230-terminal
ln -s /bin/true /usr/sbin/ttyd
ln -s /bin/true /usr/sbin/tmux
EMERGE
cat > "$d/portageq" <<'QUERY'
#!/bin/sh
if [ "$*" = 'get_repo_path / gentoo' ]; then echo /tmp/gentoo; exit 0; fi
if [ "$*" = 'has_version / media-video/pipewire[sound-server]' ]; then test -f /run/pipewire; exit; fi
test "$*" = 'has_version / >=sys-power/tlp-1.9' && test -x /usr/sbin/tlp
QUERY
# Only UID 0 is mapped in this user namespace. Validate the intended inbox
# ownership arguments, then create the directory with the mapped test UID.
cat > "$d/install" <<'INSTALL'
#!/bin/sh
if [ "$*" = '-d -m700 -o dev -g root /var/lib/x230-device/inbox' ]; then
    exec /usr/bin/install -d -m700 /var/lib/x230-device/inbox
fi
exec /usr/bin/install "$@"
INSTALL
chmod +x "$d/emerge" "$d/portageq" "$d/install"
printf '%s\n' 'c1:12345:respawn:/sbin/agetty 38400 tty1 linux' \
    'c2:2345:respawn:/sbin/agetty 38400 tty2 linux' > "$d/etc/inittab"
bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --dev /dev --proc /proc \
    --ro-bind "$d/init" /proc/1/comm --ro-bind /usr/bin /usr/bin --ro-bind /usr/lib /usr/lib --symlink usr/bin /bin \
    --symlink usr/bin /sbin --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --bind "$d/etc" /etc --dir /run --tmpfs /usr/local --tmpfs /usr/sbin \
    --ro-bind /usr/bin/true /usr/sbin/cage --ro-bind "$d/rc-update" /usr/sbin/rc-update \
    --ro-bind "$d/rc-service" /usr/sbin/rc-service \
    --ro-bind "$d/emerge" /usr/sbin/emerge \
    --ro-bind "$d/install" /usr/sbin/install \
    --ro-bind /usr/bin/true /usr/sbin/tlp-stat --ro-bind "$d/portageq" /usr/sbin/portageq \
    --ro-bind /usr/bin/true /usr/sbin/google-chrome-stable --ro-bind /usr/bin/true /usr/sbin/dbus-run-session \
    --ro-bind /usr/bin/false /usr/bin/systemctl \
    --ro-bind "$d/x230-setup" /test --tmpfs /tmp /bin/bash -eu <<'INNER'
/test/install.sh
grep -Fx 'c1:12345:respawn:/usr/local/lib/x230-kiosk/tty1 /sbin/agetty 38400 tty1 linux' /etc/inittab
cp /etc/inittab /tmp/installed
/test/install.sh
cmp /tmp/installed /etc/inittab
cd /usr/local/lib/x230-kiosk
rm session.py
printf '#!/bin/sh\nexit 1\n' > kiosk.py
cp feed /tmp/original-feed
/test/install.sh updates
cmp kiosk.py /test/kiosk.py
cmp session.py /test/session.py
cmp feed /tmp/original-feed
python3 -I kiosk.py check
cmp /tmp/installed /etc/inittab
test ! -e power.py
test ! -e terminal.py
test ! -e system_info.py
mkdir -p /var/lib /usr/local/sbin
test ! -e /test/device.key
/test/install.sh auto
/test/install.sh auto
cmp /test/device.pub device.pub
test -e device-enabled
test -L /etc/runlevels/default/x230-device
test "$(stat -c %a /var/lib/x230-device/record)" = 600
test "$(stat -c %a /var/lib/x230-device/inbox)" = 700
/usr/local/sbin/x230-device boot
test ! -e terminal.py
test ! -e system_info.py
test ! -e /etc/sudoers.d/x230-kiosk-system
# Neither the existing device enrollment nor an update may opt in to Sway.
test ! -e desktop-enabled
printf '#!/bin/sh\necho dev L\n' > /usr/sbin/passwd
chmod +x /usr/sbin/passwd
if ./install.sh desktop; then exit 1; fi
test ! -e desktop-enabled
printf '#!/bin/sh\necho dev P\n' > /usr/sbin/passwd
printf '#!/bin/sh\necho --ready-fd\n' > /usr/sbin/swaylock
chmod +x /usr/sbin/swaylock
for tool in sway swaymsg amixer foot nmcli nmtui; do ln -s /bin/true /usr/sbin/$tool; done
mkdir /etc/pam.d
# Exercise the actual emerge arguments before and after Gentoo's category move.
mkdir -p /tmp/gentoo/gui-apps/foot /tmp/gentoo/gui-terms/foot
touch /tmp/gentoo/gui-apps/foot/Manifest
./install.sh desktop
grep -Fx gui-apps/foot /tmp/foot-atom
./install.sh disable-desktop
rm /etc/pam.d/swaylock /tmp/foot-atom
mv /tmp/gentoo/gui-apps/foot/Manifest /tmp/gentoo/gui-terms/foot/Manifest
./install.sh desktop
grep -Fx gui-terms/foot /tmp/foot-atom
/test/install.sh desktop
test -f desktop-enabled
./install.sh android-check
ln -s /bin/true /usr/sbin/modprobe
if ./install.sh android; then exit 1; fi
test ! -f waydroid-enabled
# Retry after the old installer wrote its keyword file and hit masked gbinder.
kw=/etc/portage/package.accept_keywords
mkdir -p /var/db/repos/guru/app-containers/waydroid "$kw"
echo 'app-containers/waydroid ~amd64' > "$kw/x230-waydroid"
echo custom > "$kw/x230-waydroid-deps"
if ./install.sh android; then exit 1; fi
grep -Fx custom "$kw/x230-waydroid-deps"
rm "$kw/x230-waydroid-deps"
touch /run/pipewire
./install.sh android
test -f /run/waydroid-init
test -f waydroid-enabled
test -L /etc/runlevels/default/waydroid
rm /run/pipewire /run/waydroid-init
./install.sh android
test -f /run/waydroid-init
./install.sh disable-android
test ! -L /etc/runlevels/default/waydroid
./install.sh disable-desktop
test ! -f desktop-enabled
cmp /tmp/installed /etc/inittab
cp /test/device.bin /var/lib/x230-device/inbox/update
echo garbage >> /var/lib/x230-device/inbox/update
if /usr/local/sbin/x230-device boot; then exit 1; fi
cmp kiosk.py /test/kiosk.py
rm /var/lib/x230-device/inbox/update
./install.sh disable-auto
test ! -e /etc/init.d/x230-device
test ! -e device-enabled
test ! -L /etc/runlevels/default/x230-device
/test/install.sh auto
echo unrelated > /usr/local/sbin/x230-os
if /test/install.sh system; then exit 1; fi
grep -Fx unrelated /usr/local/sbin/x230-os
rm /usr/local/sbin/x230-os
/test/install.sh system
/test/install.sh system
cmp system_info.py /test/system_info.py
cmp /usr/local/sbin/x230-os /test/maintenance.py
cmp /usr/local/bin/x230-kernel /test/x230-kernel
cmp /etc/tlp.d/50-x230-kiosk.conf /test/50-x230-kiosk.conf
cmp feed /tmp/original-feed
test -L /etc/runlevels/default/tlp
test -e /run/tlp-started
visudo -c
rule=/etc/sudoers.d/x230-kiosk-system
test "$(stat -c %a "$rule")" = 440
test "$(grep -o '/usr/local/sbin/x230-os [a-z-]*' "$rule" | wc -l)" = 7
grep -Fq '/usr/local/sbin/x230-os check' "$rule"
if grep -Eq 'apply|emerge|\*' "$rule"; then exit 1; fi
/usr/local/sbin/x230-os status
if /usr/local/sbin/x230-os apply; then exit 1; fi
./install.sh disable-system
test ! -e /etc/tlp.d/50-x230-kiosk.conf
test ! -e "$rule"
test ! -e /usr/local/sbin/x230-os
test ! -L /etc/runlevels/default/tlp
/usr/sbin/rc-update add tlp default
/test/install.sh system
test ! -e /etc/tlp.d/50-x230-kiosk.conf
/test/install.sh terminal
/test/install.sh terminal
cmp terminal.py /test/terminal.py
cmp feed /tmp/original-feed
test ! -e /etc/sudoers.d/x230-kiosk-power
./install.sh disable-terminal
test ! -e terminal.py
test ! -e /etc/init.d/x230-lid
if /test/install.sh lid; then exit 1; fi  # The sandbox has no sleep device.
test ! -e /etc/init.d/x230-lid
cp -r /test /tmp/with-lid
echo 'import sys; assert sys.argv[1:] == ["--check"]' > /tmp/with-lid/lid.py
/tmp/with-lid/install.sh lid
/tmp/with-lid/install.sh lid
test -e /run/lid-started
test -L /etc/runlevels/default/x230-lid
cmp /test/x230-lid /etc/init.d/x230-lid
cmp /tmp/installed /etc/inittab
echo unrelated > /etc/init.d/x230-lid
if /tmp/with-lid/install.sh lid; then exit 1; fi
if ./install.sh disable-lid; then exit 1; fi
grep -Fx unrelated /etc/init.d/x230-lid
cp /test/x230-lid /etc/init.d/x230-lid
./install.sh disable-lid
test ! -e /run/lid-started
test ! -L /etc/runlevels/default/x230-lid
test ! -e /etc/init.d/x230-lid
test ! -e lid.py
/tmp/with-lid/install.sh lid
test "$(RUNLEVEL=1 ./tty1 /bin/echo tty1)" = tty1
test "$(RUNLEVEL=3 ./tty1 /bin/echo tty1)" = "--autologin dev --noissue tty1"
test "$(RUNLEVEL=3 ./tty1 /bin/echo tty1)" = tty1
test ! -e /etc/sudoers.d/x230-kiosk-power
brightness_rule=/etc/udev/rules.d/99-x230-kiosk-brightness.rules
/test/install.sh brightness
/test/install.sh brightness
cmp /test/brightness.py brightness.py
cmp /test/99-x230-kiosk-brightness.rules "$brightness_rule"
cmp /tmp/installed /etc/inittab
cmp feed /tmp/original-feed
test ! -e /etc/sudoers.d/x230-kiosk-power
echo 'existing rule' > "$brightness_rule"
if /test/install.sh brightness; then exit 1; fi
if ./install.sh disable-brightness; then exit 1; fi
grep -Fx 'existing rule' "$brightness_rule"
cp /test/99-x230-kiosk-brightness.rules "$brightness_rule"
./install.sh disable-brightness
test ! -e "$brightness_rule"
test ! -e brightness.py
/test/install.sh power
/test/install.sh power
/test/install.sh brightness
/test/install.sh terminal
/test/install.sh updates
cmp power.py /test/power.py
cmp brightness.py /test/brightness.py
python3 -I power.py /bin/true
visudo -c
test "$(stat -c %a /etc/sudoers.d/x230-kiosk-power)" = 440
test "$(cat /etc/sudoers.d/x230-kiosk-power)" = 'dev ALL=(root) NOPASSWD: /sbin/shutdown -h -P now, /sbin/shutdown -r now'
./install.sh disable-power
test ! -e /etc/sudoers.d/x230-kiosk-power
test ! -e power.py
cmp /tmp/installed /etc/inittab
./install.sh disable
test ! -e /etc/init.d/x230-device
test ! -e /usr/local/sbin/x230-device
test ! -e device-enabled
test ! -e "$rule"
test ! -e system_info.py
test ! -e /usr/local/bin/x230-kernel
test -L /etc/runlevels/default/tlp
test ! -e terminal.py
test ! -e /run/lid-started
test ! -L /etc/runlevels/default/x230-lid
test ! -e /etc/init.d/x230-lid
test ! -e lid.py
test ! -e "$brightness_rule"
test ! -e brightness.py
cmp /etc/inittab inittab.original
test ! -e /etc/profile.d/zz-x230-kiosk.sh
sed -i /tty2/d /etc/inittab
if /test/install.sh; then exit 1; fi
test ! -e /etc/profile.d/zz-x230-kiosk.sh
INNER
