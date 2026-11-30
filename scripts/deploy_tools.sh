#!/usr/bin/env bash
# Deploy the support tools service (Billing REST + Incidents MCP) to Azure App Service (Linux, Python).
# Code deployment built by App Service (Oryx) → no container registry / ACR Tasks needed
# (ACR Tasks are not allowed on trial subscriptions). Idempotent: re-run to deploy a new version.
# Plan: F1 (free) by default — set TOOLS_SKU=B1 for always-on. Costs & cleanup: docs/runbook.md
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

: "${RESOURCE_GROUP:?set RESOURCE_GROUP in .env}"
: "${LOCATION:=swedencentral}"
: "${TOOLS_API_KEY:?set TOOLS_API_KEY in .env}"
: "${APPROVER_API_KEY:?set APPROVER_API_KEY in .env}"
SKU="${TOOLS_SKU:-F1}"
PLAN="${TOOLS_PLAN_NAME:-contosopay-plan}"

# Web app name must be globally unique — generated once and remembered in .env
if [ -z "${TOOLS_WEBAPP_NAME:-}" ]; then
  TOOLS_WEBAPP_NAME="contosopay-tools-$(python3 -c 'import secrets;print(secrets.token_hex(3))')"
  echo "TOOLS_WEBAPP_NAME=$TOOLS_WEBAPP_NAME" >> .env
fi

# Build folder = only what the service needs (never .env, .venv, .git)
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
cp -r tools/support_tools "$BUILD/"
cp -r data "$BUILD/support_tools/data"
find "$BUILD" -name __pycache__ -prune -exec rm -rf {} +
cat > "$BUILD/requirements.txt" << 'REQ'
fastapi>=0.115
uvicorn[standard]>=0.30
pydantic>=2.7
fastmcp>=2.12
mcp>=1.12
REQ

echo "→ Deploying $TOOLS_WEBAPP_NAME (App Service $SKU, Python 3.12)"
(cd "$BUILD" && az webapp up -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" -l "$LOCATION" \
   --plan "$PLAN" --sku "$SKU" --os-type Linux --runtime "PYTHON:3.12" -o none)

echo "→ Configuring startup, settings and tags"
az webapp config set -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" -o none \
  --startup-file "python -m uvicorn support_tools.app:app --host 0.0.0.0 --port 8000"
az webapp config appsettings set -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" -o none --settings \
  TOOLS_API_KEY="$TOOLS_API_KEY" APPROVER_API_KEY="$APPROVER_API_KEY" \
  SCM_DO_BUILD_DURING_DEPLOYMENT=true WEBSITES_PORT=8000
az webapp update -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" --https-only true --set tags.project=contosopay -o none
az webapp restart -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" -o none

URL="https://$(az webapp show -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP" --query defaultHostName -o tsv)"
echo "Tools service: $URL   → set TOOLS_BASE_URL=$URL in .env"
for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
  if curl -fsS "$URL/health"; then echo; exit 0; fi
  sleep 15
done
echo "Health check not OK yet (first start can take a few minutes). Retry: curl $URL/health"
echo "Logs: az webapp log tail -n $TOOLS_WEBAPP_NAME -g $RESOURCE_GROUP"
