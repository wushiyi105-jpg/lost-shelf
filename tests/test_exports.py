import csv
import hashlib
import io
import json
import zipfile

from lost_shelf.app.service import build_exports


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_exports_are_real_files_with_hashes_and_deterministic_zip(tmp_path):
    first = build_exports(tmp_path / "packet")
    out = tmp_path / "packet"
    for name in (
        "unclaimed.csv",
        "matches.csv",
        "handovers.csv",
        "check.json",
        "SHA256SUMS.txt",
        "lost-shelf-pack.zip",
    ):
        assert (out / name).is_file(), name
    assert (out / "receipts" / "CL-2026-001.md").is_file()
    assert first["packet_sha256"] == _sha(out / "lost-shelf-pack.zip")

    check = json.loads((out / "check.json").read_text("utf-8"))
    assert check["counts"]["items"] == 8
    assert check["counts"]["claims"] == 1
    assert check["version"] == "0.1.10"
    for name, digest in check["source_hashes"].items():
        assert digest == _sha(out / name), name

    rows = list(csv.DictReader(io.StringIO((out / "unclaimed.csv").read_text("utf-8"))))
    assert len(rows) == 7
    assert all("private_feature" not in row for row in rows)
    assert "橙色小猫贴纸" not in (out / "unclaimed.csv").read_text("utf-8")
    assert "橙色小猫贴纸" not in (out / "matches.csv").read_text("utf-8")
    assert "伞柄没有贴纸" not in (out / "matches.csv").read_text("utf-8")
    assert "138****0201" not in (out / "unclaimed.csv").read_text("utf-8")

    with zipfile.ZipFile(out / "lost-shelf-pack.zip") as archive:
        names = set(archive.namelist())
        assert "unclaimed.csv" in names
        assert "check.json" in names
        assert "receipts/CL-2026-001.md" in names
        assert archive.read("unclaimed.csv") == (out / "unclaimed.csv").read_bytes()

    second = build_exports(tmp_path / "packet")
    assert second["packet_sha256"] == first["packet_sha256"]
