#!/bin/bash
# usage: restart_viz.sh dev|prod  — restarts only the Jarvis viz server (no synthetic live_writer)
ENVNAME=$1; [ "$ENVNAME" = prod ] && AIENV=production || AIENV=development
# Voice/typed input to the AI router: DEV only.
if [ "$ENVNAME" = dev ] && [ -x "$HOME/ai/projects/jarvis-router-dev/jarvis-ask" ]; then
  export JARVIS_ASK_ENABLED=1 JARVIS_ASK_CMD="$HOME/ai/projects/jarvis-router-dev/jarvis-ask"
else
  unset JARVIS_ASK_ENABLED JARVIS_ASK_CMD
fi
cd "$HOME/jarvis-web" || exit 1
for pid in $(pgrep -f "python3 .*jarvis-web/server.py 8080|python3 server.py 8080"); do kill "$pid"; done
sleep 1
OPENCLAW_AI_INTELLIGENCE_ENVIRONMENT=$AIENV setsid nohup python3 "$HOME/jarvis-web/server.py" 8080 </dev/null >"$HOME/jarvis-web/server.log" 2>&1 &
sleep 2
pgrep -af "jarvis-web/server.py 8080"
curl -s -o /dev/null -w "root %{http_code}\n" http://127.0.0.1:8080/
curl -s "http://127.0.0.1:8080/api/events?env=$ENVNAME" | tr -d "\n" | head -c 200; echo
OTHER=$([ "$ENVNAME" = prod ] && echo dev || echo prod)
curl -s -o /dev/null -w "cross-env %{http_code}\n" "http://127.0.0.1:8080/api/events?env=$OTHER"
