# FollowMe 云端服务镜像：只复制源码，不安装任何第三方依赖。
# 选 slim 基础镜像 + 纯标准库，是为了在 2 核 2G 的实例上构建和运行都不吃资源，
# 也让码道流水线里的构建步骤没有 pip 失败点。
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    FOLLOWME_HOST=0.0.0.0 \
    FOLLOWME_PORT=8080 \
    FOLLOWME_DB_PATH=/data/followme.db

WORKDIR /app

COPY apps/server/src ./src

RUN useradd --create-home --uid 10001 followme \
    && mkdir -p /data \
    && chown -R followme:followme /data /app

USER followme

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).status==200 else 1)"

CMD ["python", "-m", "followme_server"]
