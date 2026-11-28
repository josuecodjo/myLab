FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask==3.0.3 requests==2.32.3 \
      opentelemetry-distro==0.49b2 opentelemetry-exporter-otlp==1.28.2 \
 && opentelemetry-bootstrap -a install
COPY *.py ./
