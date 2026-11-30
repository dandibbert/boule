#!/usr/bin/env bash
set -euo pipefail

# Boule non-root single-process runner for Bero (§2.4)
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export BOULE_DATA_DIR="${BOULE_DATA_DIR:-${ROOT_DIR}/data}"
export BOULE_HOST="${BOULE_HOST:-127.0.0.1}"
export BOULE_PORT="${BOULE_PORT:-8765}"
export BOULE_STATIC_DIR="${BOULE_STATIC_DIR:-${ROOT_DIR}/frontend/dist}"

cd "${ROOT_DIR}"
exec "${ROOT_DIR}/.venv/bin/uvicorn" backend.main:app \
  --host "${BOULE_HOST}" \
  --port "${BOULE_PORT}" \
  --proxy-headers \
  --forwarded-allow-ips="127.0.0.1,::1"
