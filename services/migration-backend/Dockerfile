# Databunk migration backend (FastAPI). Needs MongoDB; see docker-compose.yml.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY BUNK_SECURITY_POLICY.md ./

RUN useradd --system --uid 10001 bunk && chown -R bunk /srv
USER bunk

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# No access log: addresses hold one-time sign-in codes and report links, and callers' IP addresses.
# Behind Dokploy's Traefik the client address arrives in X-Forwarded-For. Only the private networks where the proxy runs are trusted
# to say who the caller is, so an address made up by the caller is ignored.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fd00::/8
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--proxy-headers"]
