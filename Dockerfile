FROM python:3.11-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --user-group app && mkdir -p var
ENV HOST=0.0.0.0 PORT=8000 TWIGGY_ENV=production PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health')"
# A mounted disk arrives owned by root: hand it to the unprivileged user, then drop root.
CMD ["sh", "-c", "chown -R app:app var && exec setpriv --reuid=app --regid=app --clear-groups python -m app"]
