FROM node:22-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app
WORKDIR /app

COPY pyproject.toml /app/pyproject.toml
COPY backend /app/backend
RUN pip install --no-cache-dir /app

COPY --from=frontend-build /app/frontend/dist /app/backend/static
COPY .env.example /app/.env.example
COPY scripts /app/scripts

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--app-dir", "/app", "--host", "0.0.0.0", "--port", "8000"]
