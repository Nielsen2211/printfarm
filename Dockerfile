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
