import os
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("LOST_SHELF_DB", str(Path(tempfile.mkdtemp()) / "test.db"))

from lost_shelf.adapters import db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_database():
    """每个用例从同一份种子重建，避免测试互相污染。"""
    db.reset_database()
    yield
