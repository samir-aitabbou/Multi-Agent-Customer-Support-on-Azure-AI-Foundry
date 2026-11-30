# Support API image — build from the project root:  docker build -t contosopay-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY tools ./tools
COPY data ./data
RUN pip install .

RUN useradd --create-home appuser
USER appuser

# In Azure: use a managed identity (AZURE_EXCLUDE_MANAGED_IDENTITY=false) with the Azure AI User role.
ENV AZURE_EXCLUDE_MANAGED_IDENTITY=false
EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8080/health')"
CMD ["uvicorn", "contosopay.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
