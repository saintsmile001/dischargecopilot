#!/bin/bash
# Launch all three Discharge Copilot agents in parallel.

set -e

echo "Starting Discharge Copilot agents..."
echo ""

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
  echo "Environment loaded from .env"
else
  echo "No .env file found. Copy .env.example to .env and fill in your values."
  exit 1
fi

if [ -z "$OPENAI_API_KEY" ]; then
  echo "OPENAI_API_KEY is not set. Edit .env and try again."
  exit 1
fi

echo ""
echo "Starting agents on:"
echo "  Orchestrator     -> http://localhost:${ORCHESTRATOR_PORT:-8001}"
echo "  Safety Agent     -> http://localhost:${SAFETY_PORT:-8002}"
echo "  Translator Agent -> http://localhost:${TRANSLATOR_PORT:-8003}"
echo ""

PYTHONPATH=. python safety-agent/agent.py &
SAFETY_PID=$!
echo "Safety Agent started (PID $SAFETY_PID)"

PYTHONPATH=. python translator-agent/agent.py &
TRANSLATOR_PID=$!
echo "Translator Agent started (PID $TRANSLATOR_PID)"

sleep 2

PYTHONPATH=. python orchestrator/agent.py &
ORCH_PID=$!
echo "Orchestrator started (PID $ORCH_PID)"

echo ""
echo "All agents running. Press Ctrl+C to stop all."
echo "Health check: http://localhost:${ORCHESTRATOR_PORT:-8001}/health"

wait $SAFETY_PID $TRANSLATOR_PID $ORCH_PID
