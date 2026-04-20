#!/bin/bash
# load-viewdefinitions-e2e.sh
# PUT only the isolated e2e fixture ViewDefinitions into Aidbox, then materialize them
# as PostgreSQL materialized views in the sof schema.
# Reads AIDBOX_BASE_URL and AIDBOX_CLIENT_SECRET from .env

set -euo pipefail

AIDBOX_BASE_URL=$(grep '^AIDBOX_BASE_URL=' .env | cut -d= -f2-)
AIDBOX_CLIENT_SECRET=$(grep '^AIDBOX_CLIENT_SECRET=' .env | cut -d= -f2-)

VDEF_DIR="viewdefinitions-e2e"
SUCCESS=0
FAIL=0

echo "==> Loading e2e fixture ViewDefinitions into ${AIDBOX_BASE_URL}"
echo ""

for f in "${VDEF_DIR}"/*.json; do
  id=$(grep -o '"id"\s*:\s*"[^"]*"' "$f" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')

  http_status=$(curl -s -o /tmp/vdef_response.json -w "%{http_code}" \
    -X PUT "${AIDBOX_BASE_URL}/fhir/ViewDefinition/${id}" \
    -H "Content-Type: application/json" \
    -u "root:${AIDBOX_CLIENT_SECRET}" \
    -d @"$f")

  if [[ "$http_status" =~ ^(200|201)$ ]]; then
    echo "  [OK ${http_status}] PUT ${id}"
  else
    echo "  [FAIL ${http_status}] PUT ${id}"
    cat /tmp/vdef_response.json | head -5
    FAIL=$((FAIL + 1))
    continue
  fi

  mat_status=$(curl -s -o /tmp/mat_response.json -w "%{http_code}" \
    -X POST "${AIDBOX_BASE_URL}/fhir/ViewDefinition/${id}/\$materialize" \
    -H "Content-Type: application/json" \
    -u "root:${AIDBOX_CLIENT_SECRET}" \
    -d '{"resourceType":"Parameters","parameter":[{"name":"type","valueCode":"materialized-view"}]}')

  if [[ "$mat_status" =~ ^(200|201)$ ]]; then
    echo "  [OK ${mat_status}] MATERIALIZE ${id} -> sof (materialized-view)"
    SUCCESS=$((SUCCESS + 1))
  else
    echo "  [FAIL ${mat_status}] MATERIALIZE ${id}"
    cat /tmp/mat_response.json | head -5
    FAIL=$((FAIL + 1))
  fi

  echo ""
done

echo "==> Done: ${SUCCESS} materialized, ${FAIL} failed"

if [ "$FAIL" -gt 0 ]; then
  exit 1
fi
