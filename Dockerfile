FROM python:3.12-slim
# libgomp1: XGBoost and LightGBM. tesseract-ocr: scanned PDFs.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=5000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ src/
COPY backend/ backend/
COPY models/ models/
COPY reports/figures/ reports/figures/
RUN useradd --create-home app && mkdir -p data/cache uploads && chown -R app:app data uploads
USER app
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:5000/api/health', timeout=4)"]
CMD ["python", "-m", "backend.serve"]
