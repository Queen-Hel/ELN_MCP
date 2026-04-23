FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_SERVER_HOST=0.0.0.0 \
    MCP_SERVER_PORT=8000

WORKDIR /app

COPY setup/requirements.txt /app/setup/requirements.txt
RUN pip install --no-cache-dir -r /app/setup/requirements.txt

COPY server /app/server
COPY setup /app/setup
COPY config /app/config
COPY README.md /app/README.md
COPY USER_GUIDE.md /app/USER_GUIDE.md
COPY CONTEXT.md /app/CONTEXT.md

EXPOSE 8000

CMD ["python", "-m", "server.main"]
