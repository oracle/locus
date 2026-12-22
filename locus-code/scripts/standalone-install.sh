#!/bin/sh
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code from the download that carries its own Python and
# Node.js. The machine needs neither, and nothing needs an administrator:
# everything goes under the home folder.
#
#   sh install.sh                  install what lies next to this script
#   sh install.sh --force          also over a `locus` this installer did not write
#   sh install.sh --uninstall      remove what this script installed
#   sh install.sh --move           take the files out of the download, not a copy of them
#
#   LOCUS_CODE_PREFIX   where Locus Code goes      (default ~/.local/share/locus-code)
#   LOCUS_CODE_BIN      where the command goes     (default ~/.local/bin)
#
# Two commands are written: `locus`, and `locus-code`, the same program under
# a name that is only its own. In a project's Python environment the `locus`
# found first can be the Locus SDK's, which starts Locus Code through the
# second name.
set -eu

PREFIX="${LOCUS_CODE_PREFIX:-$HOME/.local/share/locus-code}"
BIN="${LOCUS_CODE_BIN:-$HOME/.local/bin}"
COMMAND="$BIN/locus"
ALSO="$BIN/locus-code"
PLACE="$PREFIX/standalone"
MARK="# Locus Code launcher, written by its installer."

say() { printf '%s\n' "$*"; }
fail() { printf 'install: %s\n' "$*" >&2; exit 1; }

ours() { [ -f "$1" ] && grep -qF "$MARK" "$1" 2>/dev/null; }

# A path the way a person reads it: under the home folder it starts with "~".
shown() {
  case "$1" in
    "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
    *) printf '%s' "$1" ;;
  esac
}

uninstall() {
  for command in "$COMMAND" "$ALSO"; do
    [ -e "$command" ] || continue
    if ours "$command"; then rm -f "$command"; say "Removed $(shown "$command")"
    else say "Left $(shown "$command") alone: this installer did not write it."; fi
  done
  if [ -d "$PLACE" ]; then rm -rf "$PLACE"; say "Removed $(shown "$PLACE")"; fi
  # The folder itself goes only when nothing else is in it.
  rmdir "$PREFIX" 2>/dev/null || true
  say "Your sessions, settings and sign-ins in ~/.locus were not touched."
}

FORCE=0
MOVE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --move) MOVE=1; shift ;;
    --uninstall) uninstall; exit 0 ;;
    -h|--help) sed -n '6,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) fail "unknown option: $1 (see --help)" ;;
  esac
done

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
for part in bin/locus python/bin/python3 node/bin/node; do
  [ -e "$HERE/$part" ] || fail "$part is missing next to this script: unpack the whole download"
done

# The download is built for one kind of machine, named in the file beside this script.
WANT=$(cat "$HERE/PLATFORM" 2>/dev/null || true)
case "$(uname -s)" in
  Darwin) SYSTEM=macos ;;
  Linux) SYSTEM=linux ;;
  *) fail "this installer is for macOS and Linux" ;;
esac
case "$(uname -m)" in
  arm64|aarch64) MACHINE=arm64 ;;
  x86_64|amd64) MACHINE=x64 ;;
  *) MACHINE=$(uname -m) ;;
esac
if [ -n "$WANT" ] && [ "$WANT" != "$SYSTEM-$MACHINE" ]; then
  fail "this download is for $WANT, and this machine is $SYSTEM-$MACHINE.
  Take the download for $SYSTEM-$MACHINE."
fi

if [ -e "$COMMAND" ] && ! ours "$COMMAND" && [ "$FORCE" -ne 1 ]; then
  fail "$COMMAND exists and was not written by this installer.
  Move it away, choose another folder with LOCUS_CODE_BIN, or pass --force to replace it."
fi

say "Installing Locus Code into $(shown "$PLACE")"
mkdir -p "$PREFIX" "$BIN"
rm -rf "$PLACE.new"
mkdir "$PLACE.new"
# Moved when asked to: the one-line installer unpacks the download beside its
# place, and a move is then a rename. Copied otherwise, and -p keeps the times
# of the files, so that the Python's compiled modules stay valid.
for part in bin python node licenses PLATFORM; do
  [ -e "$HERE/$part" ] || continue
  if [ "$MOVE" -eq 1 ]; then mv "$HERE/$part" "$PLACE.new/"
  else cp -Rp "$HERE/$part" "$PLACE.new/"; fi
done
rm -rf "$PLACE"
mv "$PLACE.new" "$PLACE"

cat > "$COMMAND" <<LAUNCHER
#!/bin/sh
$MARK
exec "$PLACE/bin/locus" "\$@"
LAUNCHER
chmod 755 "$COMMAND"

# The second name. One that somebody else put there stays, unless --force.
if [ -e "$ALSO" ] && ! ours "$ALSO" && [ "$FORCE" -ne 1 ]; then
  say "Left $(shown "$ALSO") alone: this installer did not write it."
else
  cat > "$ALSO" <<LAUNCHER
#!/bin/sh
$MARK
exec "$PLACE/bin/locus" code "\$@"
LAUNCHER
  chmod 755 "$ALSO"
fi

say ""
"$COMMAND" --version || fail "the installed command did not start.
  On macOS, a download made with a browser can be held back by the system until
  it is allowed in System Settings, under Privacy & Security."
say "Installed: $(shown "$COMMAND")"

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
    say "$(shown "$BIN") is not on your PATH. Add it, then open a new terminal:"
    path_advice
    ;;
esac

say ""
say "Start it in a project:"
say "    cd your-project && locus"
