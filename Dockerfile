FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 firm
COPY --chown=firm:firm . /app/
USER firm
# Only development keys are used during static asset collection and then removed.
RUN DJANGO_ENV=development python manage.py collectstatic --noinput && rm -rf /app/.local
ENV DJANGO_ENV=production
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--config", "deploy/gunicorn.conf.py"]
