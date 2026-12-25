FROM python:3.11.18-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    FLASK_APP=app.main:app HF_HOME=/opt/huggingface TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false

RUN apt-get update && apt-get install -y --no-install-recommends libpq5 libmagic1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu 'torch==2.14.1+cpu' \
    && pip install --no-cache-dir -r requirements.txt

# Keep inference startup independent of access to Hugging Face.
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('cross-encoder/ms-marco-MiniLM-L-6-v2', revision='c5ee24cb16019beea0893ab7796b1df96625c6b8', allow_patterns=['*.json', '*.txt', 'model.safetensors'])" \
    && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" \
    && chmod -R a+rX /opt/huggingface /opt/tiktoken
ENV HF_HUB_OFFLINE=1

COPY backend/app app
COPY backend/migrations migrations
COPY backend/alembic.ini .
COPY worker/tasks.py worker/tasks.py
RUN install -d -o app -g app /app/data /app/data/uploads /app/data/chroma

USER app
EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "120", "app.main:app"]
