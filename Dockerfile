FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py verifier.py README.md ./
ENV AEGIS_AUDIT_PATH=/data/audit.jsonl \
    AEGIS_SYMBOLS=XXBTZUSD,ETHUSD \
    AEGIS_EQUITY=100000 \
    AEGIS_POLL_SECONDS=15 \
    AEGIS_ENABLE_UAT=0
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--workers", "1"]
