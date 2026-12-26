FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install --upgrade pip && python -m pip install -r requirements.txt
COPY config ./config
COPY data ./data
COPY src ./src
COPY outputs ./outputs
COPY README.md ./README.md
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/outputs/audit /app/outputs/state /app/outputs/hybrid \
    && chown -R app:app /app
USER app

EXPOSE 8766
CMD ["python", "-m", "src.river_api", "--host", "0.0.0.0", "--port", "8766"]
