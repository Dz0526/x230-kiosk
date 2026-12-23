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

kiosk_runtime_dir=
battery_pid=
cleanup() {
	if [ -n "$battery_pid" ]; then
		kill "$battery_pid" 2>/dev/null || :
		wait "$battery_pid" 2>/dev/null || :
		rm -f -- "$battery_file"
	fi
	if [ -n "$kiosk_runtime_dir" ]; then
		rm -rf -- "$kiosk_runtime_dir"
	fi
}
trap cleanup EXIT
if [ -z "${XDG_RUNTIME_DIR:-}" ]; then
	kiosk_runtime_dir=$(mktemp -d "${TMPDIR:-/tmp}/x230-kiosk.XXXXXXXX")
	export XDG_RUNTIME_DIR="$kiosk_runtime_dir"
fi

# Keep the current symlink intact for new tabs and Alt+Home.
url=$(python3 -I - "$page" "$profile_dir" <<'PY'
import json
import os
from pathlib import Path
import re
import sys
import tempfile

url = Path(sys.argv[1]).as_uri()
root = Path(sys.argv[2])
lock = root / "SingletonLock"

def profile_busy():
    # Chrome's lock is a hostname-PID symlink. Only ignore a dead local
    # owner after an unclean shutdown. Leave lock cleanup to Chrome.
    try:
        owner = os.readlink(lock)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    host, _, pid = owner.rpartition("-")
    if host != os.uname().nodename or not re.fullmatch(r"[1-9][0-9]{0,8}", pid):
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True

def configure_new_tab(path):
    # --homepage controls Alt+Home only. Preserve custom new-tab URLs.
    if path.parent.is_symlink() or path.is_symlink():
        return
    old = path.read_bytes() if path.exists() else None
    prefs = json.loads(old) if old is not None else {}
    key = "newtab_page_location_override"
    if not isinstance(prefs, dict) or prefs.get(key) == url:
        return
    current = prefs.get(key)
    defaults = ("", "chrome://newtab", "chrome://newtab/", "chrome://new-tab-page", "chrome://new-tab-page/")
    if current is not None and (not isinstance(current, str) or current.strip() not in defaults):
        print("X230 new tab: kept custom setting in", path.parent.name, file=sys.stderr)
        return
    prefs[key] = url
    path.parent.mkdir(exist_ok=True)
    if old is not None:
        backup = path.with_name("Preferences.before-x230-tabs")
        if not backup.exists():
            with backup.open("xb") as out:
                out.write(old)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "Preferences"
        staged.write_text(json.dumps(prefs, separators=(",", ":"), allow_nan=False))
        if not profile_busy() and (path.read_bytes() if path.exists() else None) == old:
            staged.replace(path)
            print("X230 new tab: configured", path.parent.name, file=sys.stderr)

def configure_profiles():
    if root.is_symlink() or profile_busy():
        print("X230 new tab: profile in use or lock unrecognized", file=sys.stderr)
        return
    state = root / "Local State"
    profile = "Default"
    if state.is_file():
        profile = json.loads(state.read_bytes()).get("profile", {}).get("last_used", profile)
    # Chrome may reopen several profiles or switch after sign-in. Only
    # create Preferences for the selected profile in the kiosk data dir.
    allowed = re.compile(r"Default|Profile [0-9]+")
    if not allowed.fullmatch(profile):
        return
    names = {p.name for p in root.iterdir() if allowed.fullmatch(p.name)}
    for name in names | {profile}:
        path = root / name / "Preferences"
        if name != profile and not path.is_file():
            continue
        try:
            configure_new_tab(path)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            print("X230 new tab setting skipped:", name, exc, file=sys.stderr)

try:
    configure_profiles()
except (OSError, ValueError, TypeError, AttributeError) as exc:
    print("X230 new tab setting skipped:", exc, file=sys.stderr)
print(url)
PY
)
# Let Chrome choose the startup tabs. A positional URL opens an extra tab
# alongside the restored session on every launch.
set -- "$browser" \
	--ozone-platform=wayland \
	--no-first-run \
	--no-default-browser-check \
	--user-data-dir="$profile_dir" \
	--homepage="$url"

if [ "${X230_DESKTOP:-}" = 1 ]; then
	set -- dbus-run-session -- /usr/bin/python3 -I /usr/local/lib/x230-kiosk/kiosk.py sway "$@"
else
	set -- dbus-run-session -- cage -s -- "$@"
fi

if [ "$app_dir" = "$HOME/.local/share/x230-kiosk/current" ]; then
	# This Gentoo session may not have UPower. Publish only the internal
	# battery reading, outside the release tree and only when it changes.
	battery_file=$HOME/.local/share/x230-kiosk/battery-status.js
	python3 -I - "$battery_file" "$$" <<'PY' &
import json
import os
from pathlib import Path
import sys
import tempfile
import time

target = Path(sys.argv[1])
home = (target.parent / "current/index.html").as_uri()
states = {"Charging": "charging", "Discharging": "discharging",
          "Not charging": "idle", "Full": "full"}

def reading():
    for pack in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        try:
            if (pack / "type").read_text().strip() != "Battery":
                continue
            if (pack / "present").exists() and (pack / "present").read_text().strip() == "0":
                continue
            level = int((pack / "capacity").read_text())
            if 0 <= level <= 100:
                try:
                    status = (pack / "status").read_text().strip()
                except OSError:
                    status = ""
                return level, states.get(status, "unknown")
        except (OSError, ValueError):
            continue
    return None, "unknown"

previous = None
while os.getppid() == int(sys.argv[2]):
    value = reading()
    if value != previous:
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp) / target.name
            staged.write_text(
                f"if (window === top && location.href === {json.dumps(home)}) "
                f"document.currentScript.dataset.battery = '{json.dumps(value)}';\n"
            )
            staged.replace(target)
        previous = value
    time.sleep(10)
PY
	battery_pid=$!
	power=/usr/local/lib/x230-kiosk/power.py
	if [ -r "$power" ] && [ "${X230_POWER_MANAGED:-}" != 1 ]; then
		set -- /usr/bin/python3 -I "$power" "$@"
	fi
fi
"$@"
