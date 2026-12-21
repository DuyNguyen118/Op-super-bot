# Build: docker build -t main.py .
# Run:   docker run -e API_KEY=... main.py
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .
COPY pipeline/ pipeline/

# The job only needs to write to articles/, so it does not run as root.
RUN useradd --no-create-home app && mkdir articles && chown app articles
USER app

ENTRYPOINT ["python", "main.py"]
