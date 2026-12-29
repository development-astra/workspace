"""Gunicorn configuration (specification section 15).

The run command passes --worker-tmp-dir /dev/shm, which App Platform requires.
"""

from __future__ import annotations

import multiprocessing
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8080')}"

# Section 15 keeps the SQLAlchemy pool small so web, worker and job processes
# all fit the managed database's connection limit. Two workers times a pool of
# five, plus overflow, stays well inside it on the smallest instance.
workers = int(os.environ.get("WEB_CONCURRENCY", min(2, multiprocessing.cpu_count())))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"

timeout = 30
graceful_timeout = 30
keepalive = 5

max_requests = 1000
max_requests_jitter = 100

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
# Never log query strings or headers that could carry personal data.
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'

preload_app = False
