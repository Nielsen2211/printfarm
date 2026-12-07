#!/usr/bin/env bash
# Build a ready-to-use Raspberry Pi image with Spoolmill on it:
#   dist/spoolmill-pi-<version>.img.xz             write it to an SD card with Raspberry Pi Imager
#   dist/spoolmill-pi.rpi-imager-manifest          lets Imager offer "Spoolmill" with Wi-Fi/user settings
#
#   sudo packaging/raspberrypi/build-image.sh
#
# Starts from the newest official Raspberry Pi OS Lite (64-bit), so Imager's settings (Wi-Fi, user, hostname, SSH)
# keep working. Inside: Spoolmill as a git clone in /opt/spoolmill (one-click updates from the app), its own
# 'spoolmill' user, a service on port 80 (http://spoolmill.local), ffmpeg for Bambu X1/H2 cameras, avahi, and the
# printer network helper (the Pi's Wi-Fi as the printers' own network while the Pi is on the cable), the setup menu
# that opens at every SSH login (spoolmill-setup) and the setup Wi-Fi "Spoolmill-Setup" when the Pi finds no network.
# Runs on an ARM Linux machine (GitHub Actions ubuntu-24.04-arm), or on x86 with qemu-user-static; needs root for loop devices.
#
# Settings:  PI_BASE_URL (another base image)  IMAGE_URL (where the .img.xz will be downloaded from)
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
VERSION="$(python3 -c 'import re; print(re.search(r"__version__ = \"(.+?)\"", open("app/__init__.py").read()).group(1))')"
BASE_URL="${PI_BASE_URL:-https://downloads.raspberrypi.com/raspios_lite_arm64_latest}"
NAME="spoolmill-pi-$VERSION"
IMAGE_URL="${IMAGE_URL:-https://github.com/Nielsen2211/printfarm/releases/download/v$VERSION/$NAME.img.xz}"
WORK="$ROOT/build/pi"
MNT="$WORK/mnt"
IMG="$WORK/$NAME.img"
[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)"; exit 1; }
for c in parted resize2fs losetup xz; do
  command -v "$c" >/dev/null || { echo "Missing $c: apt install parted e2fsprogs xz-utils"; exit 1; }
done
# ARM programs must run here: qemu registered with binfmt ("F" flag, so it works inside the chroot).
# GitHub: docker/setup-qemu-action. Elsewhere: apt install qemu-user-static (or qemu-user-binfmt) binfmt-support.
if [ "$(uname -m)" != aarch64 ] && ! ls /proc/sys/fs/binfmt_misc/ 2>/dev/null | grep -q aarch64; then
  echo "ARM emulation is not set up: apt install qemu-user-static binfmt-support (or qemu-user-binfmt)"; exit 1
fi
mkdir -p "$WORK" "$MNT" "$ROOT/dist"

LOOP=""
cleanup() {
  set +e
  for m in dev/pts dev proc sys boot/firmware ""; do mountpoint -q "$MNT/$m" && umount -l "$MNT/$m"; done
  [ -n "$LOOP" ] && losetup -d "$LOOP"
}
trap cleanup EXIT

echo "== Base image: $BASE_URL"
curl -fL --retry 3 -o "$WORK/base.img.xz" "$BASE_URL"
xz -dc "$WORK/base.img.xz" > "$IMG"
rm -f "$WORK/base.img.xz"

echo "== Room for Spoolmill and OrcaSlicer (+2.5 GB)"
truncate -s +2560M "$IMG"
parted -s "$IMG" resizepart 2 100%
LOOP="$(losetup -fP --show "$IMG")"
e2fsck -pf "${LOOP}p2" || true
resize2fs "${LOOP}p2" >/dev/null
mount "${LOOP}p2" "$MNT"
mount "${LOOP}p1" "$MNT/boot/firmware"
for m in dev dev/pts proc sys; do mount --bind "/$m" "$MNT/$m"; done
mv "$MNT/etc/resolv.conf" "$WORK/resolv.conf.orig" 2>/dev/null || true
cp /etc/resolv.conf "$MNT/etc/resolv.conf"

# Which kind of first-boot settings this Raspberry Pi OS understands (Trixie: cloud-init, Bookworm: firstrun.sh)
if [ -e "$MNT/etc/cloud/cloud.cfg" ]; then INIT=cloudinit-rpi; else INIT=systemd; fi
echo "== Imager settings format: $INIT"

echo "== Spoolmill (git clone, so updates work from the app)"
git clone -q --no-local "$ROOT" "$MNT/opt/spoolmill"
git -C "$MNT/opt/spoolmill" checkout -q -B main
git -C "$MNT/opt/spoolmill" remote set-url origin https://github.com/Nielsen2211/printfarm.git
git -C "$MNT/opt/spoolmill" config branch.main.remote origin
git -C "$MNT/opt/spoolmill" config branch.main.merge refs/heads/main
git -C "$MNT/opt/spoolmill" update-ref refs/remotes/origin/main HEAD   # the app's first update check fetches the real one
# the working tree may hold changes that are not committed yet (a test build): copy the files over
cp -a app packaging run.py requirements.txt install.sh "$MNT/opt/spoolmill/"

echo "== Packages and service (inside the image, emulated ARM; takes a while)"
chroot "$MNT" /bin/bash -euo pipefail <<'CHROOT'
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
apt-get update -qq
apt-get install -y -qq --no-install-recommends python3-venv python3-pip git ffmpeg openssl avahi-daemon ca-certificates \
  network-manager dnsmasq-base nftables iw rfkill >/dev/null   # network tools: Settings → Printer network
/opt/spoolmill/install.sh --user spoolmill --port 80 --no-start --appliance --with-slicer
apt-get clean
rm -rf /var/lib/apt/lists/* /root/.cache
CHROOT
rm -f "$MNT/etc/resolv.conf"
if [ -e "$WORK/resolv.conf.orig" ] || [ -L "$WORK/resolv.conf.orig" ]; then mv "$WORK/resolv.conf.orig" "$MNT/etc/resolv.conf"; fi
cat > "$MNT/etc/motd" <<'MOTD'

  Spoolmill is running.  Open  http://spoolmill.local  in a browser on your network.
  Setup menu (Wi-Fi, address, password, updates):  spoolmill-setup

MOTD
cleanup
LOOP=""
trap - EXIT

echo "== Compressing"
EXTRACT_SIZE="$(stat -c %s "$IMG")"
EXTRACT_SHA="$(sha256sum "$IMG" | cut -d' ' -f1)"
xz -T0 -6 -f "$IMG"
mv "$IMG.xz" "$ROOT/dist/"
XZ="$ROOT/dist/$NAME.img.xz"
DL_SIZE="$(stat -c %s "$XZ")"
DL_SHA="$(sha256sum "$XZ" | cut -d' ' -f1)"

# A manifest for Raspberry Pi Imager: "Content Repository → Use custom URL/file", or double-click it.
python3 - "$ROOT/dist/spoolmill-pi.rpi-imager-manifest" <<PY
import json, sys
dev = lambda name, tags, desc: {"name": name, "tags": tags, "description": desc, "matching_type": "inclusive",
                                "capabilities": []}
manifest = {
  "imager": {"devices": [
    dev("Raspberry Pi 5", ["pi5-64bit"], "Raspberry Pi 5, 500 and Compute Module 5"),
    dev("Raspberry Pi 4", ["pi4-64bit"], "Raspberry Pi 4 Model B, 400 and Compute Module 4"),
    dev("Raspberry Pi 3", ["pi3-64bit"], "Raspberry Pi 3 Model B / B+ (works, but a Pi 4 or 5 is nicer)"),
  ]},
  "os_list": [{
    "name": "Spoolmill",
    "description": "Raspberry Pi OS Lite (64-bit) with Spoolmill ready to go. Set your Wi-Fi below (or later: join the Wi-Fi Spoolmill-Setup, password spoolmill), then open http://spoolmill.local",
    "icon": "https://raw.githubusercontent.com/Nielsen2211/printfarm/main/app/static/pwa/icon-192.png",
    "url": "$IMAGE_URL",
    "extract_size": $EXTRACT_SIZE,
    "extract_sha256": "$EXTRACT_SHA",
    "image_download_size": $DL_SIZE,
    "image_download_sha256": "$DL_SHA",
    "release_date": "$(date -u +%Y-%m-%d)",
    "init_format": "$INIT",
    "devices": ["pi5-64bit", "pi4-64bit", "pi3-64bit"],
    "website": "https://github.com/Nielsen2211/printfarm"
  }]
}
open(sys.argv[1], "w").write(json.dumps(manifest, indent=2) + "\n")
PY
echo "Built $XZ ($((DL_SIZE / 1048576)) MB) and dist/spoolmill-pi.rpi-imager-manifest"
