# Use a lightweight python image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY main.py .

# Expose port (default 8080)
EXPOSE 8080

# Run the server
CMD ["python", "main.py"]

