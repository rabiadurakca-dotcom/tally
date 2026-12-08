# syntax=docker/dockerfile:1

# ---- stage 1: the Python dependencies, in a virtualenv
FROM python:3.14-alpine AS deps
WORKDIR /src
COPY api/requirements.txt .
RUN python -m venv /venv \
 && /venv/bin/pip install --no-cache-dir -r requirements.txt \
 && /venv/bin/pip uninstall -y pip

 # ---- stage 2: what runs
FROM python:3.14-alpine
# OS fixes newer than the base image, nginx, and a non-root user
RUN apk --no-cache upgrade \
 && apk --no-cache add nginx \
 && adduser -D -H -u 10001 -s /sbin/nologin tally
COPY --from=deps /venv /venv
WORKDIR /app
COPY api/app/ ./app/
COPY web/ /usr/share/nginx/html/
COPY nginx/nginx.conf /etc/nginx/nginx.conf

# compile now (the container runs read-only), drop pip, and give /data to the app user
RUN python -m compileall -q /app /venv \
 && python -m pip uninstall -y pip \
 && rm -rf /usr/local/lib/python3.*/ensurepip \
 && mkdir -p /data && chown 10001:10001 /data

# the pipeline passes --build-arg GIT_SHA=<commit>
ARG GIT_SHA=dev
ENV PATH="/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GIT_SHA=$GIT_SHA \
    DATABASE_URL=sqlite:////data/tally.db DOCS_ENABLED=false

USER 10001:10001
EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/healthz', timeout=2)"

# 1. the API on 127.0.0.1:8000 in the background; if it ever stops, nginx stops too,
#    so the container exits and --restart brings it back
# 2. nginx in the foreground: the process Docker watches
CMD { uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header \
      --proxy-headers --forwarded-allow-ips 127.0.0.1; sleep 1; nginx -e /dev/stderr -s quit; } & \
    exec nginx -e /dev/stderr -g 'daemon off;'
    