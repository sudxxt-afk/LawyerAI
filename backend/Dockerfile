FROM python:3.12-slim
RUN useradd -m app && mkdir /app && chown app:app /app
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app:app . .
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
# No --proxy-headers: uvicorn would trust ANY X-Forwarded-For header,
# which defeats the app-level rate limit / lockout (H-NEW-2). If the app
# runs behind a trusted reverse proxy, add
# --proxy-headers --forwarded-allow-ips=<proxy IPs> and set the same IPs
# in TRUSTED_PROXY_IPS.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
