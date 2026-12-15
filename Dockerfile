FROM python:3.13-alpine

WORKDIR /app

COPY requirements.txt ./

ENV PYTHONUNBUFFERED=1

RUN pip3 install --no-cache-dir -r requirements.txt

COPY . ./

# Concurrency comes from WORKER_CONCURRENCY (celery_app.py), not a -c flag, so it can be set per deployment.
ENTRYPOINT ["celery", "-A", "celery_app", "worker", "--loglevel=info"]