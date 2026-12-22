# Build from the repository root: docker build -f backend/Dockerfile .
FROM python:3.13-slim
# OpenCV (pulled in by RapidOCR) needs these at runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app app
COPY samples /srv/samples
RUN useradd --system --create-home app && mkdir -p data assets && chown -R app data assets \
    && chown -R app "$(python -c 'import os, rapidocr; print(os.path.dirname(rapidocr.__file__))')"
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request as u; import os; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/api/health', timeout=4)"
# A mounted disk belongs to root at first: hand it to the app user, then run without root rights
CMD ["sh", "-c", "chown app data && export HOME=/home/app && exec setpriv --reuid=app --regid=app --init-groups uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
