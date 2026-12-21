FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg

WORKDIR /app

# Системные зависимости для matplotlib / lxml
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libfreetype6 \
        libpng16-16 \
        libxml2 \
        libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini config.yaml ./
COPY app ./app
COPY tests ./tests

RUN mkdir -p /app/data /app/reports /app/logs

EXPOSE 8000

ENTRYPOINT ["python", "-m", "app.main"]
CMD ["--help"]
