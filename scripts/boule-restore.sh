#!/usr/bin/env bash
set -euo pipefail

# Restore Boule backup + verify SQLite integrity & asset reference completeness (§15.5)
if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <path-to-boule-backup-dir> [target-data-dir]" >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="$(cd "$1" && pwd)"
TARGET_DIR="${2:-${BOULE_DATA_DIR:-${ROOT_DIR}/data}}"

if [[ ! -f "${BACKUP_DIR}/boule.db" ]]; then
  echo "Error: ${BACKUP_DIR}/boule.db not found" >&2
  exit 1
fi

echo "Stop the running Boule process before restoring live data."
mkdir -p "${TARGET_DIR}/assets"
chmod 700 "${TARGET_DIR}" "${TARGET_DIR}/assets"

# Remove stale WAL/SHM before replacing main database
rm -f "${TARGET_DIR}/boule.db-wal" "${TARGET_DIR}/boule.db-shm"
cp "${BACKUP_DIR}/boule.db" "${TARGET_DIR}/boule.db"
chmod 600 "${TARGET_DIR}/boule.db"

if [[ -d "${BACKUP_DIR}/assets" ]]; then
  cp -a "${BACKUP_DIR}/assets/." "${TARGET_DIR}/assets/"
fi

# Verify SQLite PRAGMA integrity_check and asset reference integrity
"${ROOT_DIR}/.venv/bin/python" - "${TARGET_DIR}" <<'PY'
import sqlite3, sys
from pathlib import Path

data_dir = Path(sys.argv[1]).resolve()
db_path = data_dir / "boule.db"
assets_dir = data_dir / "assets"

conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row
try:
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise SystemExit(f"SQLite integrity check FAILED: {integrity}")

    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        raise SystemExit(f"SQLite foreign_key_check FAILED: {len(fk_errors)} violations")

    missing_files = []
    for row in conn.execute("SELECT id, storage_path FROM assets WHERE status != 'deleted'"):
        if not (assets_dir / row["storage_path"]).exists():
            missing_files.append((row["id"], row["storage_path"]))
    if missing_files:
        raise SystemExit(f"Missing {len(missing_files)} asset files on disk: {missing_files[:5]}")

    print(f"Restore verified OK: {db_path} (SQLite integrity=ok, foreign_keys=ok, assets=complete)")
finally:
    conn.close()
PY
