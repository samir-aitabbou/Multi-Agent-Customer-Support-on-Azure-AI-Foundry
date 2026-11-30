#!/usr/bin/env bash
# Deploy the support tools service (Billing REST + Incidents MCP) to Azure Container Apps.
# Explicit steps (works across Azure CLI versions): ACR → cloud build → environment → app.
# Idempotent: re-run it to deploy a new version. Costs & cleanup: docs/runbook.md
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

: "${RESOURCE_GROUP:?set RESOURCE_GROUP in .env}"
: "${LOCATION:=swedencentral}"
: "${TOOLS_APP_NAME:=contosopay-tools}"
: "${TOOLS_API_KEY:?set TOOLS_API_KEY in .env}"
: "${APPROVER_API_KEY:?set APPROVER_API_KEY in .env}"
ENV_NAME="${TOOLS_ENV_NAME:-contosopay-env}"
TAGS="project=contosopay"

az extension add --name containerapp --upgrade --only-show-errors

# 1. Registry (name must be globally unique, alphanumeric) — remembered in .env
if [ -z "${ACR_NAME:-}" ]; then
  ACR_NAME="contosopay$(python3 -c 'import secrets;print(secrets.token_hex(3))')"
  echo "ACR_NAME=$ACR_NAME" >> .env
fi
if ! az acr show -n "$ACR_NAME" -g "$RESOURCE_GROUP" -o none 2>/dev/null; then
  echo "→ Creating registry $ACR_NAME (Basic)"
  az acr create -n "$ACR_NAME" -g "$RESOURCE_GROUP" -l "$LOCATION" --sku Basic --tags $TAGS -o none
fi

# 2. Build the image in Azure (no local Docker needed)
TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M)"
IMAGE="$ACR_NAME.azurecr.io/contosopay-tools:$TAG"
echo "→ Building $IMAGE"
az acr build -r "$ACR_NAME" -t "contosopay-tools:$TAG" -f tools/Dockerfile . -o none

# 3. Container Apps environment (creates a Log Analytics workspace)
if ! az containerapp env show -n "$ENV_NAME" -g "$RESOURCE_GROUP" -o none 2>/dev/null; then
  echo "→ Creating environment $ENV_NAME"
  az containerapp env create -n "$ENV_NAME" -g "$RESOURCE_GROUP" -l "$LOCATION" --tags $TAGS -o none
fi

# 4. Create or update the app (system identity pulls from the registry, keys stored as secrets)
if ! az containerapp show -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" -o none 2>/dev/null; then
  echo "→ Creating app $TOOLS_APP_NAME"
  az containerapp create -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" --environment "$ENV_NAME" \
    --image "$IMAGE" --registry-server "$ACR_NAME.azurecr.io" --registry-identity system \
    --ingress external --target-port 8090 --min-replicas 0 --max-replicas 2 \
    --secrets "tools-api-key=$TOOLS_API_KEY" "approver-api-key=$APPROVER_API_KEY" \
    --env-vars TOOLS_API_KEY=secretref:tools-api-key APPROVER_API_KEY=secretref:approver-api-key \
    --tags $TAGS -o none
else
  echo "→ Updating app $TOOLS_APP_NAME"
  az containerapp secret set -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" \
    --secrets "tools-api-key=$TOOLS_API_KEY" "approver-api-key=$APPROVER_API_KEY" -o none
  az containerapp update -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" --image "$IMAGE" -o none
fi

FQDN=$(az containerapp show -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" --query properties.configuration.ingress.fqdn -o tsv)
echo "Tools service: https://$FQDN   → set TOOLS_BASE_URL=https://$FQDN in .env"
for i in 1 2 3 4 5 6; do curl -fsS "https://$FQDN/health" && echo && exit 0; sleep 10; done
echo "Health check not OK yet (cold start). Retry: curl https://$FQDN/health"
