#!/bin/bash
# Creates a local venv on first run, loads settings from .env, and starts LiteLLM on :4000.
set -e
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  python3 -m venv venv
  ./venv/bin/pip install -q -r requirements.txt
fi
[ -s .env ] || { echo "Copy .env.example to .env and fill it in first."; exit 1; }
set -a; source ./.env; set +a
: "${AIRIA_GATEWAY_HOST:?set AIRIA_GATEWAY_HOST in .env}"
: "${AWS_REGION:?set AWS_REGION in .env}"
sed -e "s#{{AIRIA_GATEWAY_HOST}}#${AIRIA_GATEWAY_HOST}#g" -e "s#{{AWS_REGION}}#${AWS_REGION}#g" \
  config.yaml > .config.rendered.yaml
exec ./venv/bin/litellm --config .config.rendered.yaml --port 4000
