FROM python:3.12-slim

WORKDIR /app

# No third-party deps — stdlib only — but keep requirements.txt for future
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt || true

COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY server.py ./

ENV PYTHONUNBUFFERED=1 \
    PORT=8000 \
    HOST=0.0.0.0

EXPOSE 8000

CMD ["python", "-u", "server.py"]
