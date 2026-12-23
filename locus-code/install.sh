#!/bin/sh
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code with one command. The machine needs no Python and no
# Node.js, and nothing needs an administrator: everything goes under the
# home folder.
#
#   curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
#
# Options go after `sh -s --`:
#
#   --version <number>     install that version, not the one this script names
#   --force                also over a `locus` this installer did not write
#   --uninstall            remove what was installed
#
#   LOCUS_CODE_VERSION     the same as --version
#   LOCUS_CODE_PREFIX      where Locus Code goes      (default ~/.local/share/locus-code)
#   LOCUS_CODE_BIN         where the command goes     (default ~/.local/bin)
#   LOCUS_CODE_DOWNLOADS   where the releases are fetched from
set -eu

# The release this script installs. It moves with each release of Locus Code.
VERSION="0.1.4"
DOWNLOADS="https://github.com/oracle/locus/releases/download"
RELEASES="https://github.com/oracle/locus/releases"
MARK="# Locus Code launcher, written by its installer."

say() { printf '%s\n' "$*"; }
fail() { printf 'install: %s\n' "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }
ours() { [ -f "$1" ] && grep -qF "$MARK" "$1" 2>/dev/null; }

usage() {
  say "Installs Locus Code: the command \`locus\`, with its own Python and Node.js."
  say ""
  say "  curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh"
  say ""
  say "Options, after \`sh -s --\`:"
  say "  --version <number>     install that version, not $VERSION"
  say "  --force                also over a \`locus\` this installer did not write"
  say "  --uninstall            remove what was installed"
  say ""
  say "  LOCUS_CODE_VERSION     the same as --version"
  say "  LOCUS_CODE_PREFIX      where Locus Code goes      (default ~/.local/share/locus-code)"
  say "  LOCUS_CODE_BIN         where the command goes     (default ~/.local/bin)"
  say "  LOCUS_CODE_DOWNLOADS   where the releases are fetched from"
}

# The kind of machine, as the downloads name it: macos-arm64, linux-x64, ...
platform() {
  case "$(uname -s)" in
    Darwin) system=macos ;;
    Linux) system=linux ;;
    *) fail "Locus Code runs on macOS and Linux, and this is $(uname -s)." ;;
  esac
  case "$(uname -m)" in
    arm64|aarch64) machine=arm64 ;;
    x86_64|amd64) machine=x64 ;;
    *) fail "there is no download for this kind of machine ($(uname -m)).
  With Python 3.11 or later, the wheel on $RELEASES installs with pipx." ;;
  esac
  # A terminal that runs under Rosetta says Intel on a Mac with Apple silicon.
  if [ "$system" = macos ] && [ "$machine" = x64 ] &&
    [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then
    machine=arm64
  fi
  # The Python and the Node.js inside the download are built for glibc.
  if [ "$system" = linux ] && { ls /lib/ld-musl-* >/dev/null 2>&1 || ldd --version 2>&1 | grep -qi musl; }; then
    fail "this Linux uses musl (Alpine), and the download is built for glibc.
  With Python 3.11 or later, the wheel on $RELEASES installs with pipx."
  fi
  say "$system-$machine"
}

# fetch <address> <file> [shown]: with a progress bar when a person watches.
fetch() {
  if has curl; then
    bar=-s
    [ "${3:-}" = shown ] && [ -t 2 ] && bar=-#
    curl -fL "$bar" -S --proto '=https,file' --proto-redir '=https' --retry 2 -o "$2" "$1"
  else
    wget -q -O "$2" "$1"
  fi
}

# A path the way a person reads it: under the home folder it starts with "~".
shown() {
  case "$1" in
    "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
    *) printf '%s' "$1" ;;
  esac
}

digest() {
  if has sha256sum; then sha256sum "$1" | cut -d' ' -f1
  elif has shasum; then shasum -a 256 "$1" | cut -d' ' -f1
  else openssl dgst -sha256 -r "$1" | cut -d' ' -f1
  fi
}

uninstall() {
  for command in "$BIN/locus" "$BIN/locus-code"; do
    [ -e "$command" ] || continue
    if ours "$command"; then rm -f "$command"; say "Removed $(shown "$command")"
    else say "Left $(shown "$command") alone: this installer did not write it."; fi
  done
  if [ -d "$PREFIX/standalone" ]; then
    rm -rf "$PREFIX/standalone"; say "Removed $(shown "$PREFIX/standalone")"
  fi
  # The folder itself goes only when nothing else is in it.
  rmdir "$PREFIX" 2>/dev/null || true
  say "Your sessions, settings and sign-ins in ~/.locus were not touched."
}

main() {
  PREFIX="${LOCUS_CODE_PREFIX:-$HOME/.local/share/locus-code}"
  BIN="${LOCUS_CODE_BIN:-$HOME/.local/bin}"
  version="${LOCUS_CODE_VERSION:-$VERSION}"
  base="${LOCUS_CODE_DOWNLOADS:-$DOWNLOADS}"
  force=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --version) [ $# -ge 2 ] || fail "--version needs a number"; version="$2"; shift 2 ;;
      --version=*) version="${1#--version=}"; shift ;;
      --force) force="--force"; shift ;;
      --uninstall) uninstall; exit 0 ;;
      -h|--help) usage; exit 0 ;;
      *) fail "unknown option: $1 (see --help)" ;;
    esac
  done
  case "$version" in
    ''|*[!0-9A-Za-z.+-]*) fail "not a version: $version" ;;
  esac
  # Only https, or a folder on this machine: nothing arrives unencrypted.
  case "$base" in
    https://*|file://*) ;;
    *) fail "LOCUS_CODE_DOWNLOADS is not an https address: $base" ;;
  esac
  has tar || fail "this needs tar"
  has curl || has wget || fail "this needs curl or wget"
  has sha256sum || has shasum || has openssl ||
    fail "nothing here computes a SHA-256 checksum (sha256sum, shasum or openssl),
  so the download could not be checked. Nothing was installed."

  kind=$(platform)
  name="locus-code-$version-$kind"
  from="${base%/}/locus-code-v$version"
  # Unpacked beside its place, so that installing it is a rename and not a
  # second copy. A folder an interrupted run left behind goes first.
  mkdir -p "$PREFIX"
  rm -rf "$PREFIX"/.download.* 2>/dev/null || true
  work=$(mktemp -d "$PREFIX/.download.XXXXXX")
  trap 'rm -rf "$work"; rmdir "$PREFIX" 2>/dev/null || true' EXIT
  trap 'exit 130' INT TERM

  say "Locus Code $version for $kind"
  fetch "$from/SHA256SUMS" "$work/SHA256SUMS" 2>/dev/null ||
    fail "release $version was not found.
  The releases are listed on $RELEASES"
  expected=$(awk -v file="$name.tar.gz" '$2 == file || $2 == "*" file { print $1; exit }' "$work/SHA256SUMS")
  [ -n "$expected" ] || fail "release $version has no download for $kind.
  With Python 3.11 or later, its wheel on $RELEASES installs with pipx."

  say "Downloading $name.tar.gz"
  fetch "$from/$name.tar.gz" "$work/$name.tar.gz" shown ||
    fail "the download did not arrive: $from/$name.tar.gz"
  [ "$(digest "$work/$name.tar.gz")" = "$expected" ] ||
    fail "the download does not match the checksum its release names.
  Nothing was installed. Try again; if it happens twice, report it on
  https://github.com/oracle/locus/issues"

  tar -xzf "$work/$name.tar.gz" -C "$work"
  [ -f "$work/$name/install.sh" ] || fail "the download holds no installer. Nothing was installed."
  # shellcheck disable=SC2086  # $force is one word or none
  sh "$work/$name/install.sh" --move $force
}

# Nothing runs until the whole script has arrived.
main "$@"
