FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000

# One worker keeps memory low and the keep-alive pinger single; threads handle parallel requests.
# Grading can take over a minute, so the timeout is longer than gunicorn's default of 30s.
CMD ["sh", "-c", "exec gunicorn run:app --bind 0.0.0.0:${PORT:-5000} --workers 1 --threads 8 --timeout 120"]
