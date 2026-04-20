#!/bin/bash
# load-omop-viewdefinitions.sh
# PUT all OMOP ViewDefinitions in omop-viewdefinitions/ to Aidbox via REST API
# and materialize each into the 'omop' PostgreSQL schema (set via extension on each VD).
# Reads AIDBOX_BASE_URL and AIDBOX_CLIENT_SECRET from .env

set -euo pipefail

# Load only the Aidbox vars we need
AIDBOX_BASE_URL=$(grep '^AIDBOX_BASE_URL=' .env | cut -d= -f2-)
AIDBOX_CLIENT_SECRET=$(grep '^AIDBOX_CLIENT_SECRET=' .env | cut -d= -f2-)
DB_PORT=$(grep '^AIDBOXDB_PORT=' .env | cut -d= -f2- || echo "5437")

VDEF_DIR="omop-viewdefinitions"
SUCCESS=0
FAIL=0

echo "==> Preparing omop schema in PostgreSQL"

# Drop the cohort view first (it depends on omop views and blocks their recreation)
podman exec aidbox_db psql -U postgres -d aidbox -c \
  "DROP VIEW IF EXISTS omop.icu_sepsis_cohort; DROP VIEW IF EXISTS sof.icu_sepsis_cohort;" \
  && echo "  [OK] Dropped cohort views (omop + sof)" \
  || echo "  [WARN] Could not drop cohort views (may not exist)"

# Drop old sof.omop* views (orphaned from previous runs without schema extension)
podman exec aidbox_db psql -U postgres -d aidbox -c \
  "DROP VIEW IF EXISTS sof.omopperson, sof.omopvisitoccurrence, sof.omopconditionoccurrence, sof.omopmeasurement, sof.omopdrugexposure;" \
  && echo "  [OK] Dropped old sof.omop* views" \
  || echo "  [WARN] Could not drop sof.omop* views (may not exist)"

# Create the omop schema if it doesn't exist
podman exec aidbox_db psql -U postgres -d aidbox -c \
  "CREATE SCHEMA IF NOT EXISTS omop;" \
  && echo "  [OK] Schema omop ready"

echo ""
echo "==> Loading OMOP ViewDefinitions into ${AIDBOX_BASE_URL}"
echo ""

for f in "${VDEF_DIR}"/*.json; do
  id=$(grep -o '"id"\s*:\s*"[^"]*"' "$f" | head -1 | sed 's/.*"\([^"]*\)"$/\1/')

  # Step 1: PUT the ViewDefinition (includes schema extension -> omop schema)
  http_status=$(curl -s -o /tmp/vdef_response.json -w "%{http_code}" \
    -X PUT "${AIDBOX_BASE_URL}/ViewDefinition/${id}" \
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

  # Step 2: Materialize — schema is read from the extension on the ViewDefinition (omop)
  mat_status=$(curl -s -o /tmp/mat_response.json -w "%{http_code}" \
    -X POST "${AIDBOX_BASE_URL}/fhir/ViewDefinition/${id}/\$materialize" \
    -H "Content-Type: application/json" \
    -u "root:${AIDBOX_CLIENT_SECRET}" \
    -d '{"resourceType":"Parameters","parameter":[]}')

  if [[ "$mat_status" =~ ^(200|201)$ ]]; then
    echo "  [OK ${mat_status}] MATERIALIZE ${id} -> omop"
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
