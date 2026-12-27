FROM python:3.12-slim

RUN useradd --create-home --shell /bin/bash opryn

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/workspaces && chown -R opryn:opryn /app

USER opryn

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
