FROM python:3.13-slim
WORKDIR /app
COPY server.py ./
COPY static ./static
ENV HOST=0.0.0.0 PORT=8080 PYTHONUNBUFFERED=1
USER nobody
EXPOSE 8080
CMD ["python", "server.py"]
