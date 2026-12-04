#!/bin/bash
# Run the Jarvis visualizer on this Mac (DEV), optionally with tunnels.
#
#   ./run_local.sh              # server.py on http://localhost:8080 (DEV)
#   ./run_local.sh --tunnels    # also localhost:18080 -> DEV, :18081 -> PROD (read-only pages)
#
# Tunnels use JARVIS_DEV_SSH / JARVIS_PROD_SSH (ssh target or ~/.ssh/config
# alias) and verify host keys. The local server never answers for PROD.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8080}"

tunnel() {
  local local_port=$1 target=$2
  pkill -f "${local_port}:127.0.0.1:8080" 2>/dev/null || true
  if [ -z "$target" ]; then
    echo "skip tunnel :$local_port (target not set)"
    return
  fi
  ssh -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=8 \
    -f -N -L "${local_port}:127.0.0.1:8080" "$target" \
    && echo "tunnel :$local_port -> $target up" \
    || echo "tunnel :$local_port -> $target failed"
}

if [ "${1:-}" = "--tunnels" ]; then
  tunnel 18080 "${JARVIS_DEV_SSH:-}"
  tunnel 18081 "${JARVIS_PROD_SSH:-}"
fi

if lsof -ti ":$PORT" >/dev/null 2>&1; then
  echo "port $PORT is busy; stop that process or set PORT=" >&2
  exit 1
fi
echo "DEV:   http://localhost:$PORT/dev-only"
OPENCLAW_AI_INTELLIGENCE_ENVIRONMENT=development exec python3 server.py "$PORT"
