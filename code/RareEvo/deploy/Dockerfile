FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir "mcp>=1.10,<2" "numpy>=1.26" "PyYAML>=6" "pydantic>=2.6"
COPY mcp_services /app/mcp_services
