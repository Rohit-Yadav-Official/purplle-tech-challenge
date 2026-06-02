FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src /app/src

ENV PYTHONPATH=/app/src
ENV STORE_INTEL_DB_PATH=/app/data/store_intel.db

EXPOSE 8000

CMD ["uvicorn", "store_intel_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
