# Spoolmill in Docker:  docker compose up -d   (see compose.yaml)
# Debian 13 (trixie): new enough for OrcaSlicer's Linux build (glibc 2.38+), on x86_64 and ARM64 alike.
FROM python:3.12-slim-trixie

WORKDIR /app
# openssl makes Spoolmill's own certificate when HTTPS is turned on in the app.
# The rest are the libraries OrcaSlicer needs for slicing in the app (same list as APT_PACKAGES in app/slicer/engine.py);
# OrcaSlicer itself is downloaded into /data with one click (Settings → Slicer), so it survives image updates.
RUN apt-get update && apt-get install -y --no-install-recommends openssl \
      libgl1 libegl1 libopengl0 libglu1-mesa libgtk-3-0t64 libwebkit2gtk-4.1-0 libsoup-3.0-0 libgstreamer1.0-0 \
      libgstreamer-plugins-base1.0-0 libsecret-1-0 libsm6 libice6 libxkbcommon0 libwayland-egl1 libfontconfig1 \
      squashfs-tools \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# OpenSCAD for Gridfinity and Make: the development snapshot from OpenSCAD's own apt repository (openscad.org/downloads),
# amd64 and arm64. Best effort: if the repository is down, the Gridfinity page can still fetch its own copy (x86_64).
RUN mkdir -p /etc/apt/keyrings && python -c "import urllib.request; open('/etc/apt/keyrings/openscad-nightly.asc', 'wb').write(urllib.request.urlopen('https://download.opensuse.org/repositories/home:t-paul/Debian_13/Release.key', timeout=60).read())" \
    && echo "deb [signed-by=/etc/apt/keyrings/openscad-nightly.asc] https://download.opensuse.org/repositories/home:/t-paul/Debian_13/ /" > /etc/apt/sources.list.d/openscad-nightly.list \
    && for i in 1 2 3; do apt-get update -qq && apt-get install -y -qq --no-install-recommends openscad-nightly && break; sleep 30; sed -i s/download.opensuse.org/downloadcontent.opensuse.org/ /etc/apt/sources.list.d/openscad-nightly.list; done \
    ; rm -rf /var/lib/apt/lists/* ; command -v openscad-nightly || echo "OpenSCAD not installed in the image"
COPY app ./app
COPY run.py .

ENV SPOOLMILL_DATA=/data \
    SPOOLMILL_INSTALL=docker \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8080 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/api/info' % os.environ.get('SPOOLMILL_PORT', '8080'), timeout=4)"
CMD ["python", "run.py"]
