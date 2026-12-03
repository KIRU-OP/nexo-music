FROM python:3.12-slim

# tini is a small init process that reaps orphaned child processes.
# This matters for native media workers (PyTgCalls/FFmpeg) in PID-limited containers.
RUN apt-get update && \
    apt-get install -y --no-install-recommends tini git ffmpeg build-essential libssl-dev && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -U pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .

# Make tini PID 1 so exited/orphaned media subprocesses are reaped.
ENTRYPOINT ["tini", "--"]
CMD ["python3", "-m", "nexo"]
