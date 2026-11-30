#!/usr/bin/env bash
# Deploy the support tools service (Billing REST + Incidents MCP) to Azure Container Apps.
# Builds the image in Azure (no local Docker needed). Usage: bash scripts/deploy_tools.sh
# Cost: Container Apps consumption (free monthly grant) + an Azure Container Registry Basic
# created by `az containerapp up` (~5 USD/month) → see docs/runbook.md "Costs & cleanup".
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

: "${RESOURCE_GROUP:?set RESOURCE_GROUP in .env}"
: "${LOCATION:=swedencentral}"
: "${TOOLS_APP_NAME:=contosopay-tools}"
: "${TOOLS_API_KEY:?set TOOLS_API_KEY in .env}"
: "${APPROVER_API_KEY:?set APPROVER_API_KEY in .env}"

az extension add --name containerapp --upgrade --only-show-errors

az containerapp up \
  --name "$TOOLS_APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --source . \
  --dockerfile tools/Dockerfile \
  --ingress external \
  --target-port 8090 \
  --env-vars TOOLS_API_KEY=secretref:tools-api-key APPROVER_API_KEY=secretref:approver-api-key \
  --secrets "tools-api-key=$TOOLS_API_KEY" "approver-api-key=$APPROVER_API_KEY" 2>/dev/null \
|| {
  # `az containerapp up` does not accept --secrets on every CLI version: create then set secrets.
  az containerapp up --name "$TOOLS_APP_NAME" --resource-group "$RESOURCE_GROUP" --location "$LOCATION" \
    --source . --dockerfile tools/Dockerfile --ingress external --target-port 8090
  az containerapp secret set -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" \
    --secrets "tools-api-key=$TOOLS_API_KEY" "approver-api-key=$APPROVER_API_KEY"
  az containerapp update -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" \
    --set-env-vars TOOLS_API_KEY=secretref:tools-api-key APPROVER_API_KEY=secretref:approver-api-key
}

az containerapp update -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" --tags project=contosopay --min-replicas 0 >/dev/null
FQDN=$(az containerapp show -n "$TOOLS_APP_NAME" -g "$RESOURCE_GROUP" --query properties.configuration.ingress.fqdn -o tsv)
echo "Tools service: https://$FQDN   → set TOOLS_BASE_URL=https://$FQDN in .env"
curl -fsS "https://$FQDN/health" && echo
