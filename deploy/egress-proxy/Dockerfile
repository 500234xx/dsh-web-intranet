FROM python:3.12-slim

WORKDIR /app
COPY proxy.py /app/proxy.py

EXPOSE 3128
ENTRYPOINT ["python3", "-u", "/app/proxy.py"]
