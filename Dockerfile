FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://pypi.org/simple

WORKDIR /app

COPY pyproject.toml README.md alembic.ini ./
COPY main.py ./
COPY app ./app
COPY tests ./tests

RUN python -m pip install --upgrade pip setuptools wheel \
    && python -m pip install --no-build-isolation ".[dev]"

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
