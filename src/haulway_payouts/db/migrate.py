import logging
import os
from pathlib import Path

from .pool import transaction

log = logging.getLogger(__name__)

LOCK = 5_129_001


def migrations_dir() -> Path:
    given = os.environ.get("MIGRATIONS_DIR")
    return Path(given) if given else Path(__file__).resolve().parents[3] / "migrations"


def migrate(folder: Path | None = None) -> list[str]:
    """Applies new files in order. Several processes may start at once, so there is a lock."""
    files = sorted((folder or migrations_dir()).glob("*.sql"))
    if not files:
        raise RuntimeError("no migrations found")
    with transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                 name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"""
        )
        known = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
        applied = []
        for file in files:
            if file.name in known:
                continue
            conn.execute(file.read_bytes())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", [file.name])
            applied.append(file.name)
            log.info("migration applied", extra={"file": file.name})
    return applied
