
FROM python:3.11-slim

# Install build dependencies plus X11/GL libraries for GUI mode
RUN apt-get update && apt-get install -y \
    build-essential \
    gcc \
    g++ \
    libgl1 \
    libgl1-mesa-dev \
    libglu1-mesa \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    x11-apps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy sim and assets
COPY sim /app/sim
COPY agent/config.yaml /app/agent_config.yaml
# Environment variables are set via docker-compose

EXPOSE 8001
ENV HEADLESS=false
ENV QT_X11_NO_MITSHM=1
CMD ["python", "sim/sim_server.py"]
