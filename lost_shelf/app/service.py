"""应用用例：柜面、登记、匹配、交割和可复核导出。"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from lost_shelf.adapters import db as repo
from lost_shelf.domain._base import DomainError
from lost_shelf.domain.reconcile import run
from lost_shelf.domain.shelf import STATUS_LABELS, receipt_lines

EXPORT_AS_OF = "2026-12-01T09:00:00+08:00"


def execute(fields: dict[str, Any]) -> dict[str, Any]:
    """旧版 CLI/Web 兼容入口：一次 CSV 对账并保存到旧 records。"""
    result = run(fields)
    return {
        "id": uuid4().hex[:12],
        "kind": "lost-shelf",
        "status": result.get("status", "ok"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "fields": fields,
        "result": result,
        "summary": result.get("summary", ""),
    }


def workbench() -> dict[str, Any]:
    data = repo.workbench_data()
    for report in data["action_reports"]:
        report["status_label"] = STATUS_LABELS.get(report["status"], report["status"])
        for candidate in report["candidates"]:
            candidate["status_label"] = STATUS_LABELS.get(candidate["status"], candidate["status"])
            candidate["private_label"] = STATUS_LABELS.get(candidate["private_result"], candidate["private_result"])
    for claim in data["claims"]:
        claim["item"] = repo.get_item(claim["item_id"])
    return data


def item_detail(item_id: str) -> dict[str, Any]:
    item = repo.get_item(item_id)
    if item is None:
        raise DomainError("物品不存在")
    item["status_label"] = STATUS_LABELS.get(item["status"], item["status"])
    item["activity"] = repo.activity_for("item", item_id)
    return item


def report_detail(report_id: str) -> dict[str, Any]:
    report = repo.get_report(report_id)
    if report is None:
        raise DomainError("失物报告不存在")
    candidates = repo.list_candidates(report_id)
    for candidate in candidates:
        candidate["status_label"] = STATUS_LABELS.get(candidate["status"], candidate["status"])
        candidate["private_label"] = STATUS_LABELS.get(candidate["private_result"], candidate["private_result"])
    return {
        "report": report,
        "status_label": STATUS_LABELS.get(report["status"], report["status"]),
        "candidates": candidates,
        "activity": repo.activity_for("report", report_id),
    }


def claim_detail(claim_id: str) -> dict[str, Any]:
    claim = repo.get_claim(claim_id)
    if claim is None:
        raise DomainError("交割记录不存在")
    claim["lines"] = receipt_lines(claim["item"], claim["report"], claim)
    return claim


def public_shelf() -> dict[str, Any]:
    data = repo.workbench_data()
    return {
        "items": [item for item in data["active_items"]],
        "counts": data["counts"],
    }


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    import csv

    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def _unclaimed_payload() -> bytes:
    items = sorted(repo.list_items(include_returned=False), key=lambda item: item["slot_id"])
    rows = [
        [
            item["id"],
            item["slot_id"],
            item["zone"],
            item["category"],
            item["color"],
            item["public_note"],
            item["found_at"],
            item["found_place"],
            STATUS_LABELS.get(item["status"], item["status"]),
        ]
        for item in items
    ]
    return _csv_bytes(
        ["item_id", "locker", "zone", "category", "color", "public_note", "found_at", "found_place", "status"],
        rows,
    )


def _matches_payload() -> bytes:
    rows: list[list[str]] = []
    for report in repo.list_reports():
        for candidate in repo.list_candidates(report["id"]):
            item = candidate.get("item") or {}
            rows.append(
                [
                    report["id"],
                    report["reporter_name"],
                    report["category"],
                    report["color"],
                    item.get("id", ""),
                    item.get("slot_id", ""),
                    ", ".join((candidate.get("public_summary") or {}).get("shared", [])),
                    STATUS_LABELS.get(candidate["private_result"], candidate["private_result"]),
                    STATUS_LABELS.get(candidate["status"], candidate["status"]),
                    candidate.get("verified_by", ""),
                ]
            )
    return _csv_bytes(
        [
            "report_id",
            "reporter",
            "category",
            "color",
            "item_id",
            "locker",
            "shared",
            "private_result",
            "status",
            "verified_by",
        ],
        rows,
    )


def _handovers_payload() -> bytes:
    rows = [
        [
            claim["receipt_no"],
            claim["item_id"],
            claim["report_id"],
            claim["handover_to"],
            claim["handover_by"],
            claim["handover_at"],
        ]
        for claim in repo.list_claims(500)
    ]
    return _csv_bytes(
        ["receipt_no", "item_id", "report_id", "handover_to", "handover_by", "handover_at"],
        rows,
    )


def _receipt_markdown(claim: dict[str, Any]) -> bytes:
    lines = [f"# 失物交割单 {claim['receipt_no']}", ""] + claim["lines"] + ["", "本单据由 Lost Shelf 本地工作台生成。"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_exports(out_dir: Path) -> dict[str, Any]:
    """写出可复核 CSV/Markdown、校验清单和确定性 ZIP。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    receipts_dir = out_dir / "receipts"
    receipts_dir.mkdir(exist_ok=True)
    for stale in receipts_dir.glob("*.md"):
        stale.unlink()
    payloads = {
        "unclaimed.csv": _unclaimed_payload(),
        "matches.csv": _matches_payload(),
        "handovers.csv": _handovers_payload(),
    }
    claims = repo.list_claims(500)
    for claim in claims:
        detail = claim_detail(claim["id"])
        payloads[f"receipts/{claim['id']}.md"] = _receipt_markdown(detail)
    source_hashes = {name: _sha256_bytes(content) for name, content in sorted(payloads.items())}
    counts = repo.health()
    check = {
        "product": "lost-shelf",
        "version": "0.1.10",
        "as_of": EXPORT_AS_OF,
        "counts": counts,
        "source_hashes": source_hashes,
    }
    payloads["check.json"] = (json.dumps(check, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    payloads["README.txt"] = (
        "Lost Shelf 交割目录\n"
        "unclaimed.csv：当前在柜、待认领物品（仅公开字段）\n"
        "matches.csv：失物报告与候选，私有核验结果单列\n"
        "handovers.csv：已交割记录\n"
        "receipts/：每一笔交割单\n"
        "check.json：计数和源文件 SHA-256\n"
    ).encode("utf-8")
    for name, content in payloads.items():
        target = out_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    sums = "".join(f"{_sha256_bytes(content)}  {name}\n" for name, content in sorted(payloads.items()))
    (out_dir / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")

    packet = out_dir / "lost-shelf-pack.zip"
    with zipfile.ZipFile(packet, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(payloads):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, payloads[name])
    packet_hash = _sha256_bytes(packet.read_bytes())
    return {
        "out_dir": str(out_dir),
        "files": sorted(payloads),
        "packet": str(packet),
        "packet_sha256": packet_hash,
        "check": check,
    }


def doctor() -> dict[str, Any]:
    return {
        **repo.health(),
        "db": str(repo.DB_PATH),
        "exports": "ready",
    }


__all__ = [
    "build_exports",
    "claim_detail",
    "doctor",
    "execute",
    "item_detail",
    "public_shelf",
    "report_detail",
    "workbench",
]
