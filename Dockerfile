FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_MODE=offline DEAL_AUTH_MODE=synthetic PORT=8080
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt && python -m pip check
COPY deal_review/ deal_review/
USER 65532:65532
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn deal_review.api:create_app --factory --host 0.0.0.0 --port \"$PORT\" --no-access-log --no-proxy-headers"]
