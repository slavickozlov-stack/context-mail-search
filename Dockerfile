FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY mailsearch ./mailsearch
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libtesseract-dev libleptonica-dev pkg-config g++ \
    && pip install --no-cache-dir '.[api,ru,docs,neural,ocr]' \
    && apt-get purge -y g++ && apt-get clean
ENV PYTHONDONTWRITEBYTECODE=1 MAILSEARCH_ROOT=/data MAILSEARCH_MODELS=/models MAILSEARCH_TESSDATA=/models/ocr
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --start-period=120s CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["uvicorn","mailsearch.api:create_app","--factory","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
