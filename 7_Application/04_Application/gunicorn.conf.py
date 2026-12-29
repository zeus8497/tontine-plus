"""Configuration gunicorn de production (surchargeable par variables d'environnement)."""
import multiprocessing
import os

bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")
workers = int(os.environ.get("WEB_CONCURRENCY") or min(4, multiprocessing.cpu_count() * 2 + 1))
threads = int(os.environ.get("GUNICORN_THREADS") or 2)
timeout = int(os.environ.get("GUNICORN_TIMEOUT") or 60)
graceful_timeout = 30
keepalive = 5
max_requests = 2000            # recycle les workers pour contenir toute fuite mémoire
max_requests_jitter = 200
worker_tmp_dir = "/dev/shm"
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()
# Le reverse proxy (Caddy) transmet X-Forwarded-* ; ProxyFix les exploite côté Flask
forwarded_allow_ips = "*"
