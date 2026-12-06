# PrintFarm in Docker:  docker compose up -d   (see compose.yaml)
FROM python:3.12-slim

WORKDIR /app
# openssl makes PrintFarm's own certificate when HTTPS is turned on in the app
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY run.py .

ENV PRINTFARM_DATA=/data \
    PRINTFARM_INSTALL=docker \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8080 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/api/info' % os.environ.get('PRINTFARM_PORT', '8080'), timeout=4)"
CMD ["python", "run.py"]
