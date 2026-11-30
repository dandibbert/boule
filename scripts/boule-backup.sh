#!/usr/bin/env bash
set -euo pipefail

# Consistent SQLite online backup + assets snapshot (§15.5)
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export BOULE_DATA_DIR="${BOULE_DATA_DIR:-${ROOT_DIR}/data}"
DEST_DIR="${1:-${BOULE_DATA_DIR}/backups}"

cd "${ROOT_DIR}"
"${ROOT_DIR}/.venv/bin/python" - "${DEST_DIR}" <<'PY'
import json, sys
from pathlib import Path
from backend.services.settings_svc import create_backup_snapshot

dest = Path(sys.argv[1]).resolve()
res = create_backup_snapshot(dest)
print(json.dumps(res, indent=2, ensure_ascii=False))
PY
