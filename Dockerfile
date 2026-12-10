# Python image shared by two compose services: "logger" (the feed poller, default CMD)
# and "api" (FastAPI; compose overrides the command).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src ./src

RUN useradd --system --no-create-home app
USER app

CMD ["python", "-m", "src.poller"]
