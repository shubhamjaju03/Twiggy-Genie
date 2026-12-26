FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TWIGGY_DB=/var/lib/twiggy/app.sqlite3
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m twiggy && mkdir -p /var/lib/twiggy && chown twiggy /var/lib/twiggy
COPY main.py store.py protocol.py commerce.py genie.py engine.py ./
COPY data/ data/
COPY static/ static/
USER twiggy
EXPOSE 8000
CMD ["sh","-c","exec python -m uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
