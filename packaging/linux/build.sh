#!/usr/bin/env bash
# Build Spoolmill's Linux packages into dist/:
#   spoolmill_<version>_all.deb      Debian 12+, Ubuntu 24.04+, Raspberry Pi OS (Bookworm/Trixie), Linux Mint ...
#   spoolmill-<version>-1.noarch.rpm Fedora 39+, RHEL/Alma/Rocky 10, openSUSE (needs rpmbuild; skipped without it)
#
#   packaging/linux/build.sh
#
# The packages hold the code only (no compiled parts), so one package fits every CPU (x86, ARM, Raspberry Pi).
# The Python packages are installed into /opt/spoolmill/.venv when the package is installed (needs internet).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
VERSION="$(python3 -c 'import re,sys; print(re.search(r"__version__ = \"(.+?)\"", open("app/__init__.py").read()).group(1))')"
OUT="$ROOT/dist"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
HERE="$ROOT/packaging/linux"

stage() {   # $1 = root folder to fill
  local R="$1"
  mkdir -p "$R/opt/spoolmill" "$R/usr/lib/systemd/system" "$R/usr/bin" "$R/usr/share/doc/spoolmill"
  cp -r app run.py requirements.txt "$R/opt/spoolmill/"
  find "$R/opt/spoolmill" -name __pycache__ -type d -prune -exec rm -rf {} +
  install -m 644 "$HERE/spoolmill.service" "$R/usr/lib/systemd/system/spoolmill.service"
  install -m 755 "$HERE/spoolmill.sh" "$R/usr/bin/spoolmill"
  install -D -m 755 "$ROOT/packaging/printernet/printfarm-printernet" "$R/usr/lib/printfarm/printfarm-printernet"
  install -D -m 755 "$ROOT/packaging/osupdate/printfarm-osupdate" "$R/usr/lib/printfarm/printfarm-osupdate"
  install -D -m 755 "$ROOT/packaging/setup/printfarm-wifi" "$R/usr/lib/printfarm/printfarm-wifi"
  install -m 755 "$ROOT/packaging/setup/spoolmill-setup" "$R/usr/bin/spoolmill-setup"
  install -m 644 README.md "$R/usr/share/doc/spoolmill/README.md"
}

# ---- .deb ------------------------------------------------------------------------------------------------
D="$WORK/deb"
stage "$D"
mkdir -p "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<CONTROL
Package: spoolmill
Version: $VERSION
Section: misc
Priority: optional
Architecture: all
Maintainer: Spoolmill <noreply@github.com>
Provides: printfarm
Conflicts: printfarm
Replaces: printfarm
Depends: python3 (>= 3.11), python3-venv, python3-pip, ca-certificates, openssl, passwd, util-linux
Recommends: avahi-daemon, ffmpeg, libgtk-3-0t64 | libgtk-3-0, libwebkit2gtk-4.1-0, libgl1, libegl1, libopengl0, libglu1-mesa, libsecret-1-0, libgstreamer-plugins-base1.0-0
Homepage: https://github.com/Nielsen2211/printfarm
Description: Manage your 3D printers, from one hobby printer to a print farm
 Spoolmill runs on your own network: live status, print queue, file library,
 filament stock, cameras and phone notifications for Bambu Lab, Prusa, Elegoo,
 Creality, Anycubic, Klipper and OctoPrint printers.
 Open http://spoolmill.local after installing.
CONTROL
SIZE="$(du -sk "$D" | cut -f1)"
echo "Installed-Size: $SIZE" >> "$D/DEBIAN/control"
install -m 755 "$HERE/postinst.sh" "$D/DEBIAN/postinst"
install -m 755 "$HERE/prerm.sh" "$D/DEBIAN/prerm"
install -m 755 "$HERE/postrm.sh" "$D/DEBIAN/postrm"
DEB="$OUT/spoolmill_${VERSION}_all.deb"
dpkg-deb --root-owner-group --build "$D" "$DEB" >/dev/null
echo "Built $DEB"

# ---- .rpm ------------------------------------------------------------------------------------------------
if ! command -v rpmbuild >/dev/null; then
  echo "rpmbuild not found: skipping the .rpm (apt install rpm / dnf install rpm-build)"
  exit 0
fi
R="$WORK/rpm"
mkdir -p "$R"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,stage}
stage "$R/stage"
{
cat <<SPEC
Name:           spoolmill
Version:        $VERSION
Release:        1
Summary:        Manage your 3D printers, from one hobby printer to a print farm
License:        AGPL-3.0-only
URL:            https://github.com/Nielsen2211/printfarm
BuildArch:      noarch
Provides:       printfarm
Obsoletes:      printfarm < 0.5
Requires:       python3 >= 3.11, python3-pip, ca-certificates, openssl, shadow-utils, util-linux
Recommends:     avahi, ffmpeg-free, gtk3, webkit2gtk4.1, libsecret, mesa-libGLU
AutoReqProv:    no
%global __brp_python_bytecompile %{nil}
%global __os_install_post %{nil}
%global debug_package %{nil}

%description
Spoolmill runs on your own network: live status, print queue, file library, filament stock, cameras and phone
notifications for Bambu Lab, Prusa, Elegoo, Creality, Anycubic, Klipper and OctoPrint printers.
Open http://spoolmill.local after installing.

%install
cp -a $R/stage/. %{buildroot}/

%post
SPEC
cat "$HERE/postinst.sh"
echo
echo "%preun"
cat "$HERE/prerm.sh"
echo
echo "%postun"
cat "$HERE/postrm.sh"
echo
echo "%files"
echo "/opt/spoolmill"
echo "/usr/lib/systemd/system/spoolmill.service"
echo "/usr/bin/spoolmill"
echo "/usr/bin/spoolmill-setup"
echo "/usr/lib/printfarm"
echo "%doc /usr/share/doc/spoolmill/README.md"
} > "$R/SPECS/spoolmill.spec"
rpmbuild --quiet --define "_topdir $R" -bb "$R/SPECS/spoolmill.spec"
cp "$R"/RPMS/noarch/*.rpm "$OUT/"
echo "Built $(ls "$OUT"/spoolmill-*.rpm)"
