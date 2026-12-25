FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg flac && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# CPU-only torch first, otherwise easyocr pulls in several GB of CUDA libraries
RUN pip install --no-cache-dir torch==2.16.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
# Bake the OCR models in so the first photo isn't slow
RUN python -c "import easyocr; easyocr.Reader(['bn', 'en'], gpu=False)"

COPY *.py ./
ENV DATABASE_PATH=/data/dukandost.db
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
