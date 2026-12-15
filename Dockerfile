# One image, one service: builds the SvelteKit UI, then FastAPI serves both the API and the UI.
FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.deploy.txt .
RUN pip install --no-cache-dir -r requirements.deploy.txt
COPY api ./api
COPY dashboard/kpis.py dashboard/queries.py ./dashboard/
COPY commerceiq_ai ./commerceiq_ai
COPY src ./src
COPY sql ./sql
COPY data/cleaned ./data/cleaned
COPY reports/business_insights.md ./reports/business_insights.md
COPY --from=web /web/build ./frontend/build
COPY deploy/start.sh ./start.sh
RUN useradd -m app && chown -R app /app && chmod +x start.sh
USER app
EXPOSE 8000
CMD ["./start.sh"]
