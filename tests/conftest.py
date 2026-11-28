import os
import tempfile
from pathlib import Path

os.environ.setdefault("LOST_SHELF_DB", str(Path(tempfile.mkdtemp()) / "test.db"))
