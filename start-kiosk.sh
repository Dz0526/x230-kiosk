#!/bin/sh
set -eu

die() {
	printf 'x230-kiosk: %s\n' "$1" >&2
	exit 1
}

[ "$(id -u)" -ne 0 ] || die 'Log in on a local TTY as a regular user.'
command -v cage >/dev/null || die 'Install gui-wm/cage.'
command -v dbus-run-session >/dev/null || die 'Install sys-apps/dbus.'

if command -v google-chrome-stable >/dev/null; then
	browser=google-chrome-stable
elif command -v google-chrome >/dev/null; then
	browser=google-chrome
elif command -v chromium >/dev/null; then
	browser=chromium
else
	die 'Install www-client/google-chrome.'
fi

app_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -L)
page=$app_dir/index.html
[ -r "$page" ] && [ -r "$app_dir/assets/home.js" ] && [ -r "$app_dir/assets/home.css" ] ||
	die 'Keep index.html and assets/ next to start-kiosk.sh.'

umask 077
profile_dir=${XDG_DATA_HOME:-$HOME/.local/share}/x230-kiosk/chrome
mkdir -p -- "$profile_dir"

if [ -z "${XDG_RUNTIME_DIR:-}" ]; then
	kiosk_runtime_dir=$(mktemp -d "${TMPDIR:-/tmp}/x230-kiosk.XXXXXXXX")
	trap 'rm -rf -- "$kiosk_runtime_dir"' EXIT
	export XDG_RUNTIME_DIR="$kiosk_runtime_dir"
fi

# Chrome resolves a plain path to a specific release. Use a file URL to keep
# the current symlink intact on startup and when pressing Alt+Home.
url=$(python3 -I -c 'import pathlib, sys; print(pathlib.Path(sys.argv[1]).as_uri())' "$page")
set -- dbus-run-session -- cage -s -- "$browser" \
	--ozone-platform=wayland \
	--no-first-run \
	--no-default-browser-check \
	--user-data-dir="$profile_dir" \
	--homepage="$url" "$url"

power=/usr/local/lib/x230-kiosk/power.py
if [ "$app_dir" = "$HOME/.local/share/x230-kiosk/current" ] && [ -r "$power" ]; then
	/usr/bin/python3 -I "$power" "$@"
else
	"$@"
fi
