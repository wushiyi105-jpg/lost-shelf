"""失物柜领域规则：公开字段筛选、私有特征核验、交割状态与目录。

本模块不导入数据库、Web 或模型 SDK。所有输入都是已经规范化过的字典，
因此可以在 CLI、Web 和测试里复用同一套判断。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from ._base import DomainError

PUBLIC_FIELDS = ("category", "color", "public_note", "found_at", "found_place", "slot_id")
PRIVATE_HIDDEN = "仅工作人员可见"
LOCAL_TZ = timezone(timedelta(hours=8))
ITEM_STATUSES = ("stored", "reserved", "returned")
REPORT_STATUSES = ("open", "ready", "closed")
CANDIDATE_STATUSES = ("open", "verified", "rejected", "claimed", "closed")
PRIVATE_RESULTS = ("pending", "match", "mismatch")

STATUS_LABELS = {
    "stored": "在柜",
    "reserved": "待交割",
    "returned": "已交割",
    "open": "待核验",
    "ready": "可交割",
    "closed": "已关闭",
    "pending": "待核私有特征",
    "match": "私有特征一致",
    "mismatch": "私有特征不符",
    "verified": "已核验",
    "rejected": "已排除",
    "claimed": "已认领",
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def parse_dt(value: Any, label: str = "时间") -> datetime:
    """解析 ISO 时间；没有时区时按 +08:00 处理，统一返回 aware datetime。"""
    raw = _text(value)
    if not raw:
        raise DomainError(f"{label}不能为空")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DomainError(f"{label}格式不正确：{raw}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL_TZ)
    return dt


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes")


def normalize(value: Any) -> str:
    """比对用：去空白、去掉容易造成误判的常用标点，保留中文含义。"""
    raw = _text(value).lower()
    return "".join(ch for ch in raw if not ch.isspace() and ch not in "，,。.；;：:、/\\-—_")


def _contains(a: Any, b: Any) -> bool:
    na, nb = normalize(a), normalize(b)
    return bool(na and nb and (na == nb or na in nb or nb in na))


def _time_inside(found_at: Any, window_start: Any, window_end: Any) -> bool:
    if not (window_start or window_end):
        return False
    try:
        found = parse_dt(found_at, "拾到时间")
        start = parse_dt(window_start, "时间窗开始") if window_start else None
        end = parse_dt(window_end, "时间窗结束") if window_end else None
    except DomainError:
        return False
    if start and end:
        return start <= found <= end
    if start:
        return found >= start
    if end:
        return found <= end
    return False


def public_match(item: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """按公开字段筛候选；私有特征不参与这里。

    先以类别和颜色作为硬条件，地点与时间窗作为排序证据。只有类别和颜色
    都吻合才会进入候选，避免把“同一座场馆里所有黑色物品”全倒出来。
    """
    checks = [
        ("类别", item.get("category"), report.get("category"), 1.0),
        ("颜色", item.get("color"), report.get("color"), 0.8),
        ("地点", item.get("found_place"), report.get("place"), 0.7),
    ]
    shared: list[str] = []
    score = 0.0
    category_ok = color_ok = False
    for label, left, right, weight in checks:
        ok = _contains(left, right)
        if ok:
            shared.append(label)
            score += weight
        if label == "类别":
            category_ok = ok
        if label == "颜色":
            color_ok = ok
    time_ok = _time_inside(item.get("found_at"), report.get("window_start"), report.get("window_end"))
    if time_ok:
        shared.append("时间窗")
        score += 0.5
    return {
        "eligible": bool(category_ok and color_ok),
        "score": round(score, 2),
        "shared": shared,
        "time_ok": time_ok,
        "category_ok": category_ok,
        "color_ok": color_ok,
    }


def private_verdict(item: dict[str, Any], report: dict[str, Any]) -> str:
    """工作人员把物品私有特征和报告私有特征做一次判断。

    两边都为空时不能自动通过，必须人工补充；这是失物交割最容易出错的边界。
    """
    left = _text(item.get("private_feature"))
    right = _text(report.get("private_feature"))
    if not left or not right:
        return "pending"
    nl, nr = normalize(left), normalize(right)
    if nl == nr or nl in nr or nr in nl:
        return "match"
    return "mismatch"


def handover_block_reason(
    item: dict[str, Any],
    report: dict[str, Any],
    candidate: dict[str, Any],
) -> str | None:
    """交割前置条件；返回 None 表示可以进入交割。"""
    if item.get("status") == "returned":
        return "该物品已经交割，旧候选不能重复认领"
    if candidate.get("status") == "claimed":
        return "该候选已经生成交割记录"
    if candidate.get("private_result") != "match" or candidate.get("status") != "verified":
        return "私有特征还没有由工作人员核验一致"
    if item.get("status") == "reserved" and item.get("reserved_for") not in (None, report.get("id")):
        return f"物品已被另一份报告 {item.get('reserved_for')} 预占"
    if report.get("status") == "closed":
        return "失物报告已经关闭"
    if item.get("status") not in ("stored", "reserved"):
        return "物品当前不在可交割状态"
    return None


def item_public_view(item: dict[str, Any]) -> dict[str, Any]:
    """只返回允许贴到公共货架上的字段。"""
    return {
        "id": item.get("id"),
        "slot_id": item.get("slot_id"),
        "zone": item.get("zone"),
        "category": item.get("category"),
        "color": item.get("color"),
        "public_note": item.get("public_note"),
        "found_at": item.get("found_at"),
        "found_place": item.get("found_place"),
        "status": item.get("status"),
        "status_label": STATUS_LABELS.get(str(item.get("status")), str(item.get("status"))),
    }


def build_match_view(
    report: dict[str, Any],
    candidates: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """给匹配页准备可解释的行：公开共有项和私有核验分开。"""
    rows = []
    for candidate in candidates:
        item = candidate.get("item") or {}
        verdict = private_verdict(item, report)
        rows.append(
            {
                "candidate": candidate,
                "item": item,
                "shared": (candidate.get("public_summary") or {}).get("shared", []),
                "private_result": candidate.get("private_result") or verdict,
            }
        )
    verified = [row for row in rows if row["candidate"].get("status") == "verified"]
    pending = [row for row in rows if row["candidate"].get("status") == "open"]
    return {
        "rows": rows,
        "verified_count": len(verified),
        "pending_count": len(pending),
        "can_handover": bool(verified),
    }


def receipt_lines(
    item: dict[str, Any],
    report: dict[str, Any],
    claim: dict[str, Any],
) -> list[str]:
    """交割单正文；下载和页面共用同一份字段。"""
    return [
        f"交割单号：{claim.get('receipt_no', '')}",
        f"物品编号：{item.get('id', '')} / 柜格 {item.get('slot_id', '')}",
        f"物品公开描述：{item.get('category', '')} · {item.get('color', '')} · {item.get('public_note', '')}",
        f"拾到：{item.get('found_at', '')} · {item.get('found_place', '')}",
        f"失物报告：{report.get('id', '')} · {report.get('reporter_name', '')}",
        f"私有特征核验：{claim.get('verification_note', '') or '工作人员已核验一致'}",
        f"交割给：{claim.get('handover_to', '')}",
        f"经办人：{claim.get('handover_by', '')}",
        f"交割时间：{claim.get('handover_at', '')}",
        f"备注：{claim.get('note', '') or '无'}",
    ]


def candidate_rows(report: dict[str, Any], candidates: Iterable[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for candidate in candidates:
        item = candidate.get("item") or {}
        rows.append(
            [
                report.get("id", ""),
                candidate.get("id", ""),
                item.get("id", ""),
                item.get("slot_id", ""),
                ", ".join((candidate.get("public_summary") or {}).get("shared", [])),
                STATUS_LABELS.get(str(candidate.get("private_result")), str(candidate.get("private_result"))),
                STATUS_LABELS.get(str(candidate.get("status")), str(candidate.get("status"))),
            ]
        )
    return rows


__all__ = [
    "CANDIDATE_STATUSES",
    "ITEM_STATUSES",
    "PRIVATE_HIDDEN",
    "PRIVATE_RESULTS",
    "PUBLIC_FIELDS",
    "REPORT_STATUSES",
    "STATUS_LABELS",
    "build_match_view",
    "candidate_rows",
    "handover_block_reason",
    "iso",
    "item_public_view",
    "normalize",
    "parse_dt",
    "private_verdict",
    "public_match",
    "receipt_lines",
]
