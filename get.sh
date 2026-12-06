#!/usr/bin/env bash
# PrintFarm one-line installer for Linux and Raspberry Pi (Debian, Ubuntu, Raspberry Pi OS, Fedora, Arch, openSUSE):
#
#   curl -fsSL https://raw.githubusercontent.com/Nielsen2211/printfarm/main/get.sh | bash
#
# It installs git and Python if needed, downloads PrintFarm to ~/printfarm (or /opt/printfarm when run as root),
# and runs install.sh, which starts PrintFarm now and every time the computer starts. Run it again to repair.
# Options are passed on to install.sh, e.g.:  ... | bash -s -- --port 8080
#
# Settings:  PRINTFARM_DIR=/path  PRINTFARM_BRANCH=main  PRINTFARM_REPO=https://github.com/...
set -euo pipefail
REPO="${PRINTFARM_REPO:-https://github.com/Nielsen2211/printfarm.git}"
BRANCH="${PRINTFARM_BRANCH:-main}"
if [ "$(id -u)" -eq 0 ]; then DEFAULT_DIR=/opt/printfarm; SUDO=""; else DEFAULT_DIR="$HOME/printfarm"; SUDO="sudo"; fi
DIR="${PRINTFARM_DIR:-$DEFAULT_DIR}"

say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf '\033[31m%s\033[0m\n' "$*"; exit 1; }

say "PrintFarm: getting ready …"
[ "$(uname -s)" = Linux ] || die "This installer is for Linux. On Windows and Mac, use the installer from the Releases page."
if ! command -v git >/dev/null; then
  echo "  Installing git …"
  if command -v apt-get >/dev/null; then $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -qq && $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git ca-certificates
  elif command -v dnf >/dev/null; then $SUDO dnf install -y -q git
  elif command -v pacman >/dev/null; then $SUDO pacman -Sy --noconfirm --needed git
  elif command -v zypper >/dev/null; then $SUDO zypper --non-interactive install git
  else die "Please install git first, then run this again."; fi
fi

if [ -d "$DIR/.git" ]; then
  say "PrintFarm is already in $DIR: updating it"
  git -C "$DIR" pull --ff-only -q || echo "  (could not update; using the version that is there)"
else
  [ -e "$DIR" ] && [ -n "$(ls -A "$DIR" 2>/dev/null)" ] && die "$DIR already exists and is not PrintFarm. Set PRINTFARM_DIR to another folder."
  [ -d "$(dirname "$DIR")" ] || $SUDO mkdir -p "$(dirname "$DIR")"
  if ! GIT_TERMINAL_PROMPT=0 git clone -q --branch "$BRANCH" "$REPO" "$DIR" 2>/dev/null; then
    # The repository is private: ask for a GitHub login once (it is remembered for updates)
    [ -r /dev/tty ] || die "Could not download PrintFarm from $REPO. If it is private, run this in a terminal so it can ask for your GitHub login."
    echo "  PrintFarm's code is in a private GitHub repository. Log in once:"
    printf '  GitHub user name: ' > /dev/tty; read -r GH_USER < /dev/tty
    printf '  Token (github.com → Settings → Developer settings → Tokens): ' > /dev/tty; read -rs GH_TOKEN < /dev/tty; echo > /dev/tty
    HOST="${REPO#https://}"; HOST="${HOST%%/*}"
    git clone -q --branch "$BRANCH" -c credential.helper=store "https://$GH_USER:$GH_TOKEN@${REPO#https://}" "$DIR" \
      || die "GitHub did not accept that login."
    git -C "$DIR" remote set-url origin "$REPO"   # no token in the folder's settings; it is in git's login store
    git -C "$DIR" config credential.helper store
    printf 'protocol=https\nhost=%s\nusername=%s\npassword=%s\n\n' "$HOST" "$GH_USER" "$GH_TOKEN" | git -C "$DIR" credential approve
  fi
fi
cd "$DIR"
# The login store belongs to whoever ran this; install.sh copies nothing, so a 'printfarm' service user (root installs)
# asks for its own login in the app if the repository is private.
exec ./install.sh "$@"
