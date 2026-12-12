"""gunicorn settings:   gunicorn -c gunicorn.conf.py backend.wsgi:app   (every value can be overridden by an environment variable)"""
import os

bind = f"{os.environ.get('HOST', '0.0.0.0')}:{os.environ.get('PORT', '4173')}"
# Rate limits and login lockouts live in the database, so several workers are safe. Each worker loads the face models
# (torch) if face matching is on, so keep this small there.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = int(os.environ.get("THREADS", "4"))
timeout = int(os.environ.get("TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5
max_requests = 2000               # recycle a worker now and then (keeps memory flat)
max_requests_jitter = 200
accesslog = "-"                   # logs go to stdout/stderr (docker logs, journald...)
errorlog = "-"
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
