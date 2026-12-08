#!/bin/sh
# Builds app/static/vendor/three.min.js: the parts of three.js listed in entry.js, in one small ES module.
# The app has no build step; this file is checked in. Needs Node.js.
set -e
VERSION=0.187.0
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
cd "$tmp"
npm init -y >/dev/null
npm install --silent "three@$VERSION" esbuild@0.25
cp "$here/entry.js" .
npx esbuild entry.js --bundle --minify --format=esm --legal-comments=eof --target=es2020 \
  --outfile="$here/../../app/static/vendor/three.min.js"
cp node_modules/three/LICENSE "$here/../../app/static/vendor/three.LICENSE"
rm -rf "$tmp"
echo "three.js $VERSION -> app/static/vendor/three.min.js"
