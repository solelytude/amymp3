FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg lame && rm -rf /var/lib/apt/lists/* && lame --version | grep '3.100'
WORKDIR /app
ENV DATA_DIR=/app/data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python","bot.py"]
