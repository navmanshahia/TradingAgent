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
CMD ["uvicorn","nexus.api:app","--host","0.0.0.0","--port","8000"]
