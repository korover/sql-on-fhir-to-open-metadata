#!/bin/bash
# Stop the Aidbox + OpenMetadata demo stack
# Usage: ./stop.sh [--all]   (--all also stops the Podman machine)

set -e

echo "==> Stopping demo stack..."
podman-compose down

echo ""
echo "✓ All containers stopped."

if [ "$1" == "--all" ]; then
  echo "==> Stopping Podman machine..."
  podman machine stop
  echo "✓ Podman machine stopped."
fi
