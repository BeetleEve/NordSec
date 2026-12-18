FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=config.stand
WORKDIR /app
COPY requirements.txt deploy/constraints.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -c constraints.txt tzdata==2025.2 \
    && python -m pip check \
    && groupadd -g 10001 nordsec \
    && useradd -M -u 10001 -g nordsec -s /usr/sbin/nologin nordsec \
    && mkdir -p media staticfiles .runtime/logs backups && chown -R nordsec:nordsec media staticfiles .runtime backups
COPY manage.py ./
COPY apps/ apps/
COPY config/ config/
COPY templates/ templates/
COPY static/ static/
USER 10001:10001
# A fresh temporary build key is never reused by a running container.
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_hex(40))')" \
    python manage.py collectstatic --noinput --verbosity 0
EXPOSE 8080
CMD ["waitress-serve","--listen=0.0.0.0:8080","--threads=8","--max-request-body-size=7340032","config.wsgi:application"]
