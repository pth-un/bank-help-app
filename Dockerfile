FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-voice.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-voice.txt
COPY bank_saathi ./bank_saathi
COPY knowledge ./knowledge
COPY static ./static
COPY tessdata ./tessdata
COPY scripts ./scripts
# Validate and compile the knowledge base at build time. A lint failure stops the build.
RUN python scripts/compile_kb.py
# Pre-download the built-in speech-to-text model (about 480 MB) so the first listener does not wait.
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8', download_root='/app/data/models')" || true
EXPOSE 3000
# One worker only: sessions live in memory.
CMD ["uvicorn", "bank_saathi.main:app", "--host", "0.0.0.0", "--port", "3000", "--workers", "1"]
