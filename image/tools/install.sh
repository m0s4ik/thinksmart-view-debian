#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
# Debian on a Lenovo ThinkSmart View in one command: fetches install.py (next to this file in the repository) and
# runs it with the arguments given here. Everything it does and asks is install.py's (docs/flashing.md).
#
#   curl -fsSL https://raw.githubusercontent.com/m0s4ik/thinksmart-view-debian/main/image/tools/install.sh | sh
#   ... | sh -s -- --app home-companion          arguments go after "sh -s --"
#
# The answers are read from the terminal, not from the pipe this script comes through.
set -eu

REF=${THINKSMART_REF:-v0.6}        # the branch install.py is taken from: `main` once v0.6 is released
URL=${THINKSMART_INSTALL_URL:-https://raw.githubusercontent.com/m0s4ik/thinksmart-view-debian/$REF/image/tools/install.py}

PY=
for p in python3 python; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
        PY=$p
        break
    fi
done
if [ -z "$PY" ]; then
    echo "Python 3.9 or newer is needed and was not found."
    echo "  macOS: xcode-select --install   (or https://www.python.org/downloads/)"
    echo "  Debian, Ubuntu: sudo apt install python3 python3-venv"
    exit 1
fi
command -v curl >/dev/null 2>&1 || { echo "curl is needed and was not found."; exit 1; }

tmp=$(mktemp "${TMPDIR:-/tmp}/thinksmart-install.XXXXXX")
trap 'rm -f "$tmp"' EXIT
trap 'exit 130' INT TERM
if ! curl -fsSL "$URL" -o "$tmp"; then
    echo "Could not download the installer from $URL: check the connection and run this again."
    exit 1
fi
if (exec </dev/tty) 2>/dev/null; then
    "$PY" "$tmp" "$@" </dev/tty
else
    "$PY" "$tmp" "$@"
fi
