#!/bin/bash
# load-viewdefinitions.sh
# PUT all ViewDefinitions in viewdefinitions/ to Aidbox via REST API.
# Reads AIDBOX_BASE_URL and AIDBOX_ADMIN_PASSWORD from .env

set -euo pipefail

# Load only the Aidbox vars we need
AIDBOX_BASE_URL=$(grep '^AIDBOX_BASE_URL=' .env | cut -d= -f2-)
AIDBOX_CLIENT_SECRET=$(grep '^AIDBOX_CLIENT_SECRET=' .env | cut -d= -f2-)

VDEF_DIR="viewdefinitions"
SUCCESS=0
FAIL=0

echo "==> Loading ViewDefinitions into ${AIDBOX_BASE_URL}"
echo ""

for f in "${VDEF_DIR}"/*.json; do
  id=$(grep -o '"id"\s*:\s*"[^"]*"' "$f" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')
  http_status=$(curl -s -o /tmp/vdef_response.json -w "%{http_code}" \
    -X PUT "${AIDBOX_BASE_URL}/ViewDefinition/${id}" \
    -H "Content-Type: application/json" \
    -u "root:${AIDBOX_CLIENT_SECRET}" \
    -d @"$f")

  if [[ "$http_status" =~ ^(200|201)$ ]]; then
    echo "  [OK ${http_status}] ${id}"
    SUCCESS=$((SUCCESS + 1))
  else
    echo "  [FAIL ${http_status}] ${id}"
    cat /tmp/vdef_response.json | head -5
    FAIL=$((FAIL + 1))
  fi
done

echo ""
echo "==> Done: ${SUCCESS} loaded, ${FAIL} failed"

if [ "$FAIL" -gt 0 ]; then
  exit 1
fi
