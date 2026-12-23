#!/usr/bin/env bash
# Ship ONE synthetic tagged log line to the production Axiom dataset, to confirm
# a monitor alerts on that `event` (docs/observability.md Verification).
# Usage (from anywhere): bash backend/scripts/send_synthetic_log.sh <event> <tag>
#   e.g. bash backend/scripts/send_synthetic_log.sh ingest_source_failed 675
# The line carries source="synthetic-<tag>" and says in its msg that it is a test.
# Prompts for LOG_SHIP_URL and LOG_SHIP_TOKEN (Render backend env); the token is
# read without echo and nothing but the send time and HTTP status is printed.
# Run it in your own terminal, so the token never enters an agent transcript.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <event> <tag>" >&2
  exit 2
fi
event="$1"
tag="$2"
# Both land in a JSON string unescaped, so allow only slug characters.
for value in "$event" "$tag"; do
  if [[ ! "$value" =~ ^[a-z0-9_-]+$ ]]; then
    echo "event and tag must match [a-z0-9_-]+: $value" >&2
    exit 2
  fi
done

read -r -p "LOG_SHIP_URL (Axiom ingest URL for event-radar-logs): " LOG_SHIP_URL
read -r -s -p "LOG_SHIP_TOKEN (hidden): " LOG_SHIP_TOKEN
echo

ts="$(date -u +%Y-%m-%dT%H:%M:%S.000Z)"
source_slug="synthetic-${tag}"
body="[{\"ts\":\"${ts}\",\"level\":\"ERROR\",\"logger\":\"synthetic\",\"msg\":\"${event} source=${source_slug} (synthetic alert test, not a real failure)\",\"event\":\"${event}\",\"source\":\"${source_slug}\"}]"

status=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$LOG_SHIP_URL" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer ${LOG_SHIP_TOKEN}" \
  --data "$body")

echo "Sent at ${ts}; HTTP ${status} (200 means Axiom accepted it)"
