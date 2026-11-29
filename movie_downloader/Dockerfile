FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends aria2 ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY add_movie.py web.py index.html ./
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
CMD ["python", "web.py"]
