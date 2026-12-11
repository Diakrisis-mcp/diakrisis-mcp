FROM python:3.12-slim

# tzdata is not in slim images, and quiet hours are resolved by IANA name.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY diakrisis ./diakrisis

RUN pip install --no-cache-dir ".[web]"

# State lives outside the image so a container restart is not a data loss.
ENV DIAKRISIS_HOME=/data
RUN useradd --create-home --uid 10001 diakrisis \
 && mkdir -p /data \
 && chown -R diakrisis /data
USER diakrisis

VOLUME ["/data"]
EXPOSE 8000

# The gateway binds 0.0.0.0 inside the container; the deployment is responsible
# for keeping that private. See the HTTP notes in the README.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status==200 else 1)"

ENTRYPOINT ["diakrisis"]
CMD ["--http", "--port", "8000"]
