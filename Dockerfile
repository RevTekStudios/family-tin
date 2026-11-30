FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FAMILY_TIN_DATA=/tmp/family-tin-staging
WORKDIR /app
COPY requirements-cloud-run.txt requirements-firestore.txt requirements.txt ./
RUN pip install --no-cache-dir -r requirements-cloud-run.txt
COPY app.py durable_sqlite.py firebase_auth.py firestore_store.py photo_store.py recipe_permissions.py sqlite_store.py schema.sql ./
COPY static/ static/
COPY templates/ templates/
USER 65532:65532
CMD ["sh", "-c", "exec gunicorn --workers 1 --threads 4 --bind 0.0.0.0:${PORT:-8080} app:app"]
