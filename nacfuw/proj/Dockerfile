# One image: builds the React app, then serves it together with the API from a single address.
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY --from=web /web/dist ./static
ENV FRONTEND_DIST=/app/static
EXPOSE 5000
CMD ["sh","-c","gunicorn -w 1 --threads 4 -b 0.0.0.0:${PORT:-5000} run:app"]
