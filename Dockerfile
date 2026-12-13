FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system --create-home plaza
COPY app ./app
RUN mkdir -p app/static/uploads && chown plaza app/static/uploads
USER plaza
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]

FROM base AS test
COPY --chown=plaza tests ./tests
CMD ["python", "-m", "pytest", "-q", "tests", "--tb=short", "-p", "no:cacheprovider"]

FROM base AS production
