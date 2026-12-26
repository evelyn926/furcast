# FurCast backend: FastAPI + model + RAG + agent
# Built from the furcast folder (see compose.yaml), so that it can also copy the docs folder.

# 1. Start from an official image that already has Python
FROM python:3.12-slim

# 2. Work in this folder of the image
WORKDIR /app

# 3. Install the packages first (these layers are cached)
#    PyTorch is installed first in its CPU-only version, which is much smaller than the default GPU version
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 4. Download the embedding model now, so the container does not need to download it when it starts
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

# 5. Copy the code, the trained model and the knowledge-base documents
COPY backend/*.py ./
COPY backend/model/ ./model/
COPY docs/ ./docs/
ENV DOCS_DIR=/app/docs \
    HAYSTACK_TELEMETRY_ENABLED=False

# 6. Document the port, then start the API
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]