# Literag 后端镜像
#
# 只装核心依赖（FastAPI + PyMuPDF + qdrant-client），走降级链路也能完整跑通。
# 需要本地 BGE-M3 / Reranker 时，在下面注释处追加 torch + FlagEmbedding
# 并确保宿主机有 NVIDIA GPU（compose 里加 runtime: nvidia）。
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# PyMuPDF 需要少量系统库；字体包用于 PDF 页面渲染
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 可选：本地 Embedding / Reranker（镜像会大很多，按需开启）
# RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
#     && pip install --no-cache-dir FlagEmbedding

COPY app ./app

# 运行时产物统一落在 /app/data（compose 会把宿主机 ./data 挂进来）
ENV DATA_DIR=/app/data
RUN mkdir -p /app/data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/live || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
