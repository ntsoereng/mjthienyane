bind = "0.0.0.0:8000"
workers = 2
threads = 2
worker_class = "gthread"
timeout = 30
graceful_timeout = 30
max_requests = 1000
max_requests_jitter = 100
limit_request_line = 2048
limit_request_fields = 40
limit_request_field_size = 4096
accesslog = None
errorlog = "-"
loglevel = "warning"
# HTTPS is validated by Django's explicitly configured proxy header.
forwarded_allow_ips = ""
