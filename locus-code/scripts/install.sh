#!/bin/sh
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code for the person who runs it. Nothing needs an
# administrator: everything goes under the home folder.
#
#   sh install.sh                  install the wheel that lies next to this script
#   sh install.sh --wheel FILE     install that wheel
#   sh install.sh --uninstall      remove what this script installed
#
#   LOCUS_CODE_PREFIX   where the engine goes      (default ~/.local/share/locus-code)
#   LOCUS_CODE_BIN      where the command goes     (default ~/.local/bin)
#   LOCUS_CODE_PYTHON   the Python to make the environment with
set -eu

PREFIX="${LOCUS_CODE_PREFIX:-$HOME/.local/share/locus-code}"
BIN="${LOCUS_CODE_BIN:-$HOME/.local/bin}"
COMMAND="$BIN/locus"
ALSO="$BIN/locus-code"
MARK="# Locus Code launcher, written by its installer."
MIN_NODE=22

say() { printf '%s\n' "$*"; }
fail() { printf 'install: %s\n' "$*" >&2; exit 1; }

ours() { [ -f "$1" ] && grep -qF "$MARK" "$1" 2>/dev/null; }

python_ok() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null
}

find_python() {
  if [ -n "${LOCUS_CODE_PYTHON:-}" ]; then
    python_ok "$LOCUS_CODE_PYTHON" || fail "LOCUS_CODE_PYTHON is not a Python 3.11 or newer"
    say "$LOCUS_CODE_PYTHON"
    return
  fi
  for name in python3.13 python3.12 python3.11 python3 python; do
    found=$(command -v "$name" 2>/dev/null) || continue
    if python_ok "$found"; then say "$found"; return; fi
  done
}

uninstall() {
  for command in "$COMMAND" "$ALSO"; do
    [ -e "$command" ] || continue
    if ours "$command"; then rm -f "$command"; say "Removed $command"
    else say "Left $command alone: this installer did not write it."; fi
  done
  if [ -d "$PREFIX/venv" ]; then rm -rf "$PREFIX/venv"; say "Removed $PREFIX/venv"; fi
  # The folder itself goes only when nothing else is in it.
  rmdir "$PREFIX" 2>/dev/null || true
  say "Your sessions, settings and sign-ins in ~/.locus were not touched."
}

WHEEL=""
FORCE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --wheel) [ $# -ge 2 ] || fail "--wheel needs a file"; WHEEL="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --uninstall) uninstall; exit 0 ;;
    -h|--help) sed -n '6,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) fail "unknown option: $1 (see --help)" ;;
  esac
done

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) fail "this installer is for macOS and Linux" ;;
esac

if [ -z "$WHEEL" ]; then
  HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
  for candidate in "$HERE"/locus_code-*.whl; do
    [ -f "$candidate" ] && WHEEL="$candidate"
  done
  [ -n "$WHEEL" ] || fail "no locus_code-*.whl next to this script: name one with --wheel"
fi
[ -f "$WHEEL" ] || fail "$WHEEL is not a file"

if [ -e "$COMMAND" ] && ! ours "$COMMAND" && [ "$FORCE" -ne 1 ]; then
  fail "$COMMAND exists and was not written by this installer.
  Move it away, choose another folder with LOCUS_CODE_BIN, or pass --force to replace it."
fi

UV=$(command -v uv 2>/dev/null || true)
PYTHON=$(find_python)
if [ -z "$UV" ] && [ -z "$PYTHON" ]; then
  fail "Python 3.11 or newer is needed, and none was found.
  Install Python from https://www.python.org/downloads/ or uv from
  https://docs.astral.sh/uv/, then run this installer again."
fi

say "Installing Locus Code into $PREFIX"
rm -rf "$PREFIX/venv"
mkdir -p "$PREFIX" "$BIN"
# Packages that ship built are taken first: a dependency whose newest version
# would be compiled here, and need a C or Rust toolchain for it, is then taken
# at the newest version that ships built. The plain way is the fallback.
if [ -n "$UV" ]; then
  # uv brings a Python of its own when the machine has none new enough.
  "$UV" venv --quiet --python "${PYTHON:->=3.11}" "$PREFIX/venv"
  "$UV" pip install --quiet --only-binary :all: --python "$PREFIX/venv/bin/python" "$WHEEL" 2>/dev/null ||
    "$UV" pip install --quiet --python "$PREFIX/venv/bin/python" "$WHEEL"
else
  # -P: the folder this is run in is not searched for Python modules.
  "$PYTHON" -P -m venv "$PREFIX/venv"
  "$PREFIX/venv/bin/python" -P -m pip install --quiet --disable-pip-version-check --only-binary :all: "$WHEEL" 2>/dev/null ||
    "$PREFIX/venv/bin/python" -P -m pip install --quiet --disable-pip-version-check "$WHEEL"
fi

# The command runs the module, not the `locus` script of the environment: the
# Locus SDK installs a script of that name too. With -P, Python does not look
# for modules in the folder the command is started in: that folder is a
# project, and a file in it named like a module must not be run in its place.
cat > "$COMMAND" <<LAUNCHER
#!/bin/sh
$MARK
exec "$PREFIX/venv/bin/python" -P -m locus_code.command "\$@"
LAUNCHER
chmod 755 "$COMMAND"

# The same program under a name that is only its own: the Locus SDK's `locus`,
# found first in a project's environment, starts Locus Code through it. One
# that somebody else put there stays, unless --force.
if [ -e "$ALSO" ] && ! ours "$ALSO" && [ "$FORCE" -ne 1 ]; then
  say "Left $ALSO alone: this installer did not write it."
else
  cat > "$ALSO" <<LAUNCHER
#!/bin/sh
$MARK
exec "$PREFIX/venv/bin/python" -P -m locus_code.command code "\$@"
LAUNCHER
  chmod 755 "$ALSO"
fi

say ""
"$COMMAND" --version
say "Installed: $COMMAND"

NODE=$(command -v node 2>/dev/null || true)
NODE_MAJOR=0
if [ -n "$NODE" ]; then
  NODE_MAJOR=$("$NODE" -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)
fi
if [ "$NODE_MAJOR" -lt "$MIN_NODE" ]; then
  say ""
  say "One thing is missing: the interface needs Node.js $MIN_NODE or newer"
  if [ -n "$NODE" ]; then say "  (found version $NODE_MAJOR at $NODE)."; else say "  (none was found)."; fi
  say "  Install it from https://nodejs.org. Until then, one prompt at a time works:"
  say "      locus -p \"what does this project do?\""
fi

# The line that puts the command's folder on the PATH, for the shell the person
# uses. Each shell reads a startup file of its own: zsh, the default on macOS,
# does not read ~/.profile, and a bash that finds ~/.bash_profile skips it too.
path_advice() {
  line="export PATH=\"$BIN:\$PATH\""
  shell="${SHELL:-}"
  case "${shell##*/}" in
    fish) say "    fish_add_path \"$BIN\"" ;;
    zsh) say "    echo '$line' >> ~/.zshrc" ;;
    bash)
      if [ "$(uname -s)" != "Darwin" ]; then say "    echo '$line' >> ~/.bashrc"
      elif [ -f "$HOME/.bash_profile" ]; then say "    echo '$line' >> ~/.bash_profile"
      else say "    echo '$line' >> ~/.profile"
      fi ;;
    *) say "    echo '$line' >> ~/.profile" ;;
  esac
}

case ":$PATH:" in
  *":$BIN:"*) ;;
  *)
    say ""
    say "$BIN is not on your PATH. Add it, then open a new terminal:"
    path_advice
    ;;
esac

say ""
say "Start it in a project with:  locus"
