"""Web server settings (used by the Docker image:  gunicorn -c gunicorn.conf.py wsgi:app)."""
import os

bind = "0.0.0.0:8000"
worker_class = "gthread"
workers = 1                       # a single process: visit limits are counted in its memory
threads = int(os.environ.get("WEB_THREADS", "32"))   # simultaneous uploads, downloads and status questions
timeout = 120
graceful_timeout = 30
keepalive = 5
worker_tmp_dir = "/dev/shm"
accesslog = None                  # no log of visits
errorlog = "-"
forwarded_allow_ips = "*"         # only the reverse proxy can reach this port
preload_app = False               # background threads must start inside the worker
