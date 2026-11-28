#!/usr/bin/env bash
# start.sh [--mock] [--reinstall] [--help]: installs what the desktop app needs and starts it.
#
#   * checks that Node.js / npm and Python 3 are there (it does not install them: say where to get them);
#   * installs the app's own packages (Electron) into app/node_modules, only when they are missing or package-lock.json changed;
#   * starts the app (cd app && npm start).
#
# The firmware side is not installed here. Each family needs different tools (QEMU, a C compiler, Unicorn, ...): the app's "doctor"
# step lists what is missing and has an Install button for every item, and the commands `doctor` / `install` do the same from a
# terminal (docs/INTERFACE.md, rule 3: nothing is installed without your say).
#
#   --mock        start the app against a mock core, with no firmware, to look at the interface
#   --reinstall   remove app/node_modules and install the packages again
#   --help        this text
#
# Environment: HMIEMU_CORE sets the command the app runs as its core (default: python3 -m hmiemu); HMIEMU_WORK the work folder.
# Anything after `--` goes to Electron.

set -eu

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" && pwd)"
app="$here/app"

mock=0
reinstall=0
while [ $# -gt 0 ]; do
  case "$1" in
    --mock) mock=1 ;;
    --reinstall) reinstall=1 ;;
    -h|--help) sed -n '2,/^$/p' "$here/start.sh" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 0 ;;
    --) shift; break ;;
    *) echo "start.sh: unknown option '$1' (try --help)" >&2; exit 2 ;;
  esac
  shift
done

say() { printf '%s\n' "$*"; }
die() { printf 'start.sh: %s\n' "$*" >&2; exit 1; }

# ---- Node.js and npm (the app) ------------------------------------------------------------------------------------------------------
command -v node >/dev/null 2>&1 || die "Node.js is not installed. Install version 18 or newer (macOS: 'brew install node'; otherwise https://nodejs.org) and run this again."
command -v npm  >/dev/null 2>&1 || die "npm is not installed (it comes with Node.js: https://nodejs.org)."
node_major="$(node -p 'process.versions.node.split(".")[0]')"
[ "$node_major" -ge 18 ] 2>/dev/null || die "Node.js $(node -v) is too old; version 18 or newer is needed."

# ---- Python 3 (the core the app starts as 'python3 -m hmiemu') ----------------------------------------------------------------------
if [ "$mock" -eq 0 ] && [ -z "${HMIEMU_CORE:-}" ]; then
  command -v python3 >/dev/null 2>&1 || die "python3 is not installed. Install Python 3.9 or newer (macOS: 'brew install python'; otherwise https://www.python.org)."
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || die "Python $(python3 -c 'import platform; print(platform.python_version())') is too old; 3.9 or newer is needed."
fi

# ---- the app's packages -------------------------------------------------------------------------------------------------------------
cd "$app"
if [ "$reinstall" -eq 1 ]; then
  say "Removing app/node_modules ..."
  rm -rf node_modules
fi

# What the packages were installed from: a checksum of package.json and package-lock.json, written after a successful install.
stamp_file="node_modules/.hmiemu-installed"
want="$(cat package.json package-lock.json 2>/dev/null | cksum)"

if [ -f node_modules/electron/path.txt ] && [ -f "$stamp_file" ] && [ "$(cat "$stamp_file")" = "$want" ]; then
  say "App packages are installed."
else
  if [ -d node_modules ]; then
    say "Updating the app's packages ..."
    npm install --no-audit --no-fund
  else
    say "Installing the app's packages (Electron; the first time this downloads about 100 MB) ..."
    if [ -f package-lock.json ]; then
      npm ci --no-audit --no-fund || { say "npm ci did not work; trying npm install ..."; npm install --no-audit --no-fund; }
    else
      npm install --no-audit --no-fund
    fi
  fi
  [ -f node_modules/electron/path.txt ] || die "Electron was not installed (look at the messages above; a proxy or no network blocks its download most often)."
  printf '%s\n' "$want" > "$stamp_file"
fi

# ---- start --------------------------------------------------------------------------------------------------------------------------
if [ "$mock" -eq 1 ]; then
  say "Starting the app with the mock core ..."
  exec npm run start:mock -- "$@"
fi
say "Starting the app ..."
exec npm start -- "$@"
