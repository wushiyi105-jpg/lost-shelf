import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_old_records_database_is_stamped_then_upgraded_without_losing_legacy_rows(tmp_path):
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    conn.executescript(
        """
        CREATE TABLE records (
          id VARCHAR(24) PRIMARY KEY,
          kind VARCHAR(48) NOT NULL,
          status VARCHAR(16) NOT NULL,
          fields JSON NOT NULL,
          result JSON NOT NULL,
          created_at DATETIME NOT NULL,
          updated_at DATETIME NOT NULL
        );
        INSERT INTO records (id, kind, status, fields, result, created_at, updated_at)
        VALUES ('legacy-1', 'lost-shelf', 'ok', '{}', '{"summary": "旧记录"}', '2026-11-20 10:00:00', '2026-11-20 10:00:00');
        """
    )
    conn.commit()
    conn.close()

    env = os.environ.copy()
    env["LOST_SHELF_DB"] = str(old_db)
    code = (
        "from lost_shelf.adapters.db import init_db, health;"
        "init_db(seed=True);"
        "print(health())"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert "'items': 8" in result.stdout

    conn = sqlite3.connect(old_db)
    assert conn.execute("select count(*) from records").fetchone()[0] == 1
    assert conn.execute("select version_num from alembic_version").fetchone()[0] == "0002"
    tables = {row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
    assert {"found_items", "loss_reports", "match_candidates", "claim_events"} <= tables
    conn.close()
