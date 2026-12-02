FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nexus ./nexus
COPY frontend ./frontend
RUN useradd --create-home nexus && mkdir /data && chown nexus:nexus /data
USER nexus
ENV NEXUS_DB=/data/nexus.sqlite3
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=4 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3).read()"
CMD ["uvicorn","nexus.api:app","--host","0.0.0.0","--port","8000"]
