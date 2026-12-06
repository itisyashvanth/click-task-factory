#!/bin/bash
# Save an Anthropic API key to ~/innodata-hackathon/.env without echoing it.
set -euo pipefail
cd "$(dirname "$0")/.."
printf 'Paste your Anthropic API key and press Enter (input is hidden): '
IFS= read -rs key
echo
if [ -z "$key" ]; then
  echo "No key entered; nothing saved." >&2
  exit 1
fi
umask 077
printf 'ANTHROPIC_API_KEY=%s\nTF_LLM_MODE=auto\n' "$key" > .env
unset key
echo "saved to $(pwd)/.env (permissions 600)"
