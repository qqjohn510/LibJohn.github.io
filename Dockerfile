FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Kuala_Lumpur
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY templates ./templates
COPY migrations ./migrations
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=3)" || exit 1
EXPOSE 5000
CMD ["gunicorn", "--max-requests", "300", "--max-requests-jitter", "50", "--timeout", "120", "-w", "2", "-b", "0.0.0.0:5000", "app:app"]
