
FROM python:3.11-slim

# Install build dependencies for any packages that might need compilation
RUN apt-get update && apt-get install -y \
    build-essential \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy only agent and shared files
COPY agent /app/agent
# Environment variables are set via docker-compose

EXPOSE 8010
CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8010"]
