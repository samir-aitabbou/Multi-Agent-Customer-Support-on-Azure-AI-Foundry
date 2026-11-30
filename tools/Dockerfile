# Support tools service (Billing REST + Incidents MCP) — build from the project root:
#   docker build -f tools/Dockerfile -t contosopay-tools .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN pip install "fastapi>=0.115" "uvicorn[standard]>=0.30" "pydantic>=2.7" "fastmcp>=2.12" "mcp>=1.12"

COPY tools/support_tools ./support_tools
COPY data ./data
ENV SUPPORT_DATA_DIR=/app/data

RUN useradd --create-home appuser
USER appuser

EXPOSE 8090
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8090/health')"
CMD ["uvicorn", "support_tools.app:app", "--host", "0.0.0.0", "--port", "8090"]
