import logging


class SafeLogFilter(logging.Filter):
    """Suppress request/exception detail, which can contain client identifiers."""
    def filter(self, record):
        if record.name.startswith(("django.request", "django.security", "django.server")):
            record.msg = "HTTP request rejected or failed; inspect aggregate status metrics."
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
            record.__dict__.pop("request", None)
        return True
