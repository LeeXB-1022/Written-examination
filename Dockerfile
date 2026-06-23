FROM python:3.12-slim

WORKDIR /app

# Install system deps for newspaper3k
RUN apt-get update && apt-get install -y --no-install-recommends \
    libxml2 libxslt1.1 libjpeg62-turbo libpng16-16 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY servers/ ./servers/
COPY agent.py .

EXPOSE 8001 8002 8003

# Default: run the agent (requires servers to be running)
CMD ["python", "agent.py"]
