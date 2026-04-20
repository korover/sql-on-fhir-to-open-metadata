#!/bin/bash
# Start the Aidbox + OpenMetadata demo stack
# Usage: ./start.sh

set -e

echo "==> Starting Podman machine..."
podman machine start 2>/dev/null || echo "    (already running)"

echo "==> Starting aidbox-db..."
podman-compose up -d aidbox-db
until podman inspect aidbox_db --format "{{.State.Health.Status}}" 2>/dev/null | grep -q "healthy"; do
  echo "    waiting for aidbox-db..."; sleep 3
done
echo "    aidbox-db is healthy"

echo "==> Starting openmetadata-mysql..."
podman-compose up -d openmetadata-mysql
until podman inspect openmetadata_mysql --format "{{.State.Health.Status}}" 2>/dev/null | grep -q "healthy"; do
  echo "    waiting for openmetadata-mysql..."; sleep 3
done
echo "    openmetadata-mysql is healthy"

echo "==> Starting openmetadata-elasticsearch..."
podman-compose up -d openmetadata-elasticsearch
until podman inspect openmetadata_elasticsearch --format "{{.State.Health.Status}}" 2>/dev/null | grep -q "healthy"; do
  echo "    waiting for openmetadata-elasticsearch..."; sleep 3
done
echo "    openmetadata-elasticsearch is healthy"

echo "==> Starting aidbox..."
podman-compose up -d aidbox
echo "    aidbox started (check http://localhost:8888)"

echo "==> Running OpenMetadata DB migration (one-shot)..."
podman-compose up -d execute-migrate-all
until podman inspect execute_migrate_all --format "{{.State.Status}}" 2>/dev/null | grep -q "exited"; do
  echo "    waiting for migration..."; sleep 5
done
EXIT_CODE=$(podman inspect execute_migrate_all --format "{{.State.ExitCode}}")
if [ "$EXIT_CODE" != "0" ]; then
  echo "    ERROR: migration failed (exit code $EXIT_CODE)"
  exit 1
fi
echo "    migration completed successfully"

echo "==> Starting openmetadata-server..."
podman-compose up -d openmetadata-server
until podman inspect openmetadata_server --format "{{.State.Health.Status}}" 2>/dev/null | grep -q "healthy"; do
  echo "    waiting for openmetadata-server..."; sleep 5
done
echo "    openmetadata-server is healthy"

# Uncomment to also start Airflow ingestion:
# echo "==> Starting ingestion (Airflow)..."
# podman-compose up -d ingestion
# echo "    ingestion started (check http://localhost:8080)"

echo ""
echo "✓ Demo stack is ready!"
echo "  Aidbox:       http://localhost:8888  (admin / see .env AIDBOX_ADMIN_PASSWORD)"
echo "  OpenMetadata: http://localhost:8585  (admin@open-metadata.org / admin)"
