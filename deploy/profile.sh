# Sourced by Gentoo /etc/profile. Leave other users, VTs and SSH untouched.
if [ -t 0 ] && [ "$(tty)" = /dev/tty1 ] && [ "$(id -un)" = dev ] &&
   [ -d /run/x230-kiosk-tty1 ]; then
    exec /usr/bin/python3 -I /usr/local/lib/x230-kiosk/kiosk.py
    exit 1
fi
