#!/bin/bash
# Deploy the Jarvis visualizer to one stack and restart its server.
#
#   JARVIS_DEV_SSH=<ssh target or ~/.ssh/config alias> ./deploy.sh dev
#   JARVIS_PROD_SSH=<ssh target or alias> ./deploy.sh prod --approved-prod
#
# Host keys are verified (no StrictHostKeyChecking=no): add a new host to
# known_hosts first with `ssh <target> true` and check the fingerprint.
# Keys and users belong in ~/.ssh/config, not in this script.
# PROD changes need explicit approval, so prod requires --approved-prod.
# Nothing synthetic is started: restart_viz.sh runs only server.py.
set -euo pipefail

ENV_NAME="${1:-}"
case "$ENV_NAME" in
  dev) TARGET="${JARVIS_DEV_SSH:-}" ;;
  prod)
    TARGET="${JARVIS_PROD_SSH:-}"
    if [ "${2:-}" != "--approved-prod" ]; then
      echo "refusing: PROD deploy needs --approved-prod" >&2
      exit 2
    fi
    ;;
  *) echo "usage: $0 dev|prod [--approved-prod]" >&2; exit 2 ;;
esac
if [ -z "$TARGET" ]; then
  echo "set JARVIS_$(echo "$ENV_NAME" | tr a-z A-Z)_SSH to the ssh target or alias" >&2
  exit 2
fi

cd "$(dirname "$0")"
FILES=(server.py index.html index-connected.html index-dev-only.html index-prod-only.html
       OrbitControls.js restart_viz.sh)
for f in "${FILES[@]}"; do
  [ -f "$f" ] || { echo "missing $f" >&2; exit 1; }
done

SSH_OPTS=(-o StrictHostKeyChecking=yes -o ConnectTimeout=8)
echo "--- $ENV_NAME: copying ${#FILES[@]} files to $TARGET:~/jarvis-web/"
ssh "${SSH_OPTS[@]}" "$TARGET" 'mkdir -p ~/jarvis-web'
scp "${SSH_OPTS[@]}" "${FILES[@]}" "$TARGET:jarvis-web/"
echo "--- $ENV_NAME: restarting server"
ssh "${SSH_OPTS[@]}" "$TARGET" "chmod +x ~/jarvis-web/restart_viz.sh && ~/jarvis-web/restart_viz.sh $ENV_NAME"
