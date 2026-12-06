#!/usr/bin/env bash
# Build PrintFarm's Linux packages into dist/:
#   printfarm_<version>_all.deb      Debian 12+, Ubuntu 24.04+, Raspberry Pi OS (Bookworm/Trixie), Linux Mint ...
#   printfarm-<version>-1.noarch.rpm Fedora 39+, RHEL/Alma/Rocky 10, openSUSE (needs rpmbuild; skipped without it)
#
#   packaging/linux/build.sh
#
# The packages hold the code only (no compiled parts), so one package fits every CPU (x86, ARM, Raspberry Pi).
# The Python packages are installed into /opt/printfarm/.venv when the package is installed (needs internet).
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
  mkdir -p "$R/opt/printfarm" "$R/usr/lib/systemd/system" "$R/usr/bin" "$R/usr/share/doc/printfarm"
  cp -r app run.py requirements.txt "$R/opt/printfarm/"
  find "$R/opt/printfarm" -name __pycache__ -type d -prune -exec rm -rf {} +
  install -m 644 "$HERE/printfarm.service" "$R/usr/lib/systemd/system/printfarm.service"
  install -m 755 "$HERE/printfarm.sh" "$R/usr/bin/printfarm"
  install -D -m 755 "$ROOT/packaging/printernet/printfarm-printernet" "$R/usr/lib/printfarm/printfarm-printernet"
  install -D -m 755 "$ROOT/packaging/osupdate/printfarm-osupdate" "$R/usr/lib/printfarm/printfarm-osupdate"
  install -D -m 755 "$ROOT/packaging/setup/printfarm-wifi" "$R/usr/lib/printfarm/printfarm-wifi"
  install -m 755 "$ROOT/packaging/setup/printfarm-setup" "$R/usr/bin/printfarm-setup"
  install -m 644 README.md "$R/usr/share/doc/printfarm/README.md"
}

# ---- .deb ------------------------------------------------------------------------------------------------
D="$WORK/deb"
stage "$D"
mkdir -p "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<CONTROL
Package: printfarm
Version: $VERSION
Section: misc
Priority: optional
Architecture: all
Maintainer: PrintFarm <noreply@github.com>
Depends: python3 (>= 3.11), python3-venv, python3-pip, ca-certificates, openssl, passwd, util-linux
Recommends: avahi-daemon, ffmpeg
Homepage: https://github.com/Nielsen2211/printfarm
Description: Manage your 3D printers, from one hobby printer to a print farm
 PrintFarm runs on your own network: live status, print queue, file library,
 filament stock, cameras and phone notifications for Bambu Lab, Prusa, Elegoo,
 Creality, Anycubic, Klipper and OctoPrint printers.
 Open http://printfarm.local after installing.
CONTROL
SIZE="$(du -sk "$D" | cut -f1)"
echo "Installed-Size: $SIZE" >> "$D/DEBIAN/control"
install -m 755 "$HERE/postinst.sh" "$D/DEBIAN/postinst"
install -m 755 "$HERE/prerm.sh" "$D/DEBIAN/prerm"
install -m 755 "$HERE/postrm.sh" "$D/DEBIAN/postrm"
DEB="$OUT/printfarm_${VERSION}_all.deb"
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
Name:           printfarm
Version:        $VERSION
Release:        1
Summary:        Manage your 3D printers, from one hobby printer to a print farm
License:        Proprietary
URL:            https://github.com/Nielsen2211/printfarm
BuildArch:      noarch
Requires:       python3 >= 3.11, python3-pip, ca-certificates, openssl, shadow-utils, util-linux
Recommends:     avahi, ffmpeg-free
AutoReqProv:    no
%global __brp_python_bytecompile %{nil}
%global __os_install_post %{nil}
%global debug_package %{nil}

%description
PrintFarm runs on your own network: live status, print queue, file library, filament stock, cameras and phone
notifications for Bambu Lab, Prusa, Elegoo, Creality, Anycubic, Klipper and OctoPrint printers.
Open http://printfarm.local after installing.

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
echo "/opt/printfarm"
echo "/usr/lib/systemd/system/printfarm.service"
echo "/usr/bin/printfarm"
echo "/usr/bin/printfarm-setup"
echo "/usr/lib/printfarm"
echo "%doc /usr/share/doc/printfarm/README.md"
} > "$R/SPECS/printfarm.spec"
rpmbuild --quiet --define "_topdir $R" -bb "$R/SPECS/printfarm.spec"
cp "$R"/RPMS/noarch/*.rpm "$OUT/"
echo "Built $(ls "$OUT"/printfarm-*.rpm)"
