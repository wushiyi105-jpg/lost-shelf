"""SQLite / SQLAlchemy 适配器。业务层不导入这里。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    JSON,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    func,
    inspect,
    select,
    update,
)
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from lost_shelf.domain._base import DomainError, NotFound, RevisionConflict
from lost_shelf.domain.shelf import parse_dt, public_match

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("LOST_SHELF_DB", str(ROOT / "data" / "lost-shelf.db")))
PHOTO_DIR = Path(os.getenv("LOST_SHELF_PHOTOS", str(ROOT / "data" / "photos")))
TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat()


class Base(DeclarativeBase):
    pass


class Record(Base):
    """旧版单表记录；保留以兼容 v0.1.0/v0.1.1 的 CLI 和数据库。"""

    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))


class ShelfSlot(Base):
    __tablename__ = "shelf_slots"
    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    zone: Mapped[str] = mapped_column(String(24), index=True)
    label: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer, default=0)


class FoundItem(Base):
    __tablename__ = "found_items"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    slot_id: Mapped[str] = mapped_column(String(12), ForeignKey("shelf_slots.id"), index=True)
    zone: Mapped[str] = mapped_column(String(24), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    color: Mapped[str] = mapped_column(String(40), index=True)
    public_note: Mapped[str] = mapped_column(String(240), default="")
    found_at: Mapped[str] = mapped_column(String(40), index=True)
    found_place: Mapped[str] = mapped_column(String(80))
    private_feature: Mapped[str] = mapped_column(Text)
    finder_name: Mapped[str] = mapped_column(String(80), default="")
    photo_path: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(16), default="stored", index=True)
    reserved_for: Mapped[str | None] = mapped_column(String(24), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class LossReport(Base):
    __tablename__ = "loss_reports"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    reporter_name: Mapped[str] = mapped_column(String(80))
    reporter_contact: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(40), index=True)
    color: Mapped[str] = mapped_column(String(40), index=True)
    place: Mapped[str] = mapped_column(String(80))
    public_note: Mapped[str] = mapped_column(String(240), default="")
    window_start: Mapped[str] = mapped_column(String(40), default="")
    window_end: Mapped[str] = mapped_column(String(40), default="")
    private_feature: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class MatchCandidate(Base):
    __tablename__ = "match_candidates"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(24), ForeignKey("loss_reports.id"), index=True)
    item_id: Mapped[str] = mapped_column(String(24), ForeignKey("found_items.id"), index=True)
    public_summary: Mapped[dict[str, Any]] = mapped_column(JSON)
    private_result: Mapped[str] = mapped_column(String(16), default="pending")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    verified_by: Mapped[str] = mapped_column(String(80), default="")
    verified_at: Mapped[str] = mapped_column(String(40), default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ClaimEvent(Base):
    __tablename__ = "claim_events"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    candidate_id: Mapped[str] = mapped_column(String(24), ForeignKey("match_candidates.id"), unique=True)
    item_id: Mapped[str] = mapped_column(String(24), ForeignKey("found_items.id"), index=True)
    report_id: Mapped[str] = mapped_column(String(24), ForeignKey("loss_reports.id"), index=True)
    handover_to: Mapped[str] = mapped_column(String(80))
    handover_by: Mapped[str] = mapped_column(String(80))
    handover_at: Mapped[str] = mapped_column(String(40))
    verification_note: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class ActivityLog(Base):
    __tablename__ = "activity_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String(24), index=True)
    object_id: Mapped[str] = mapped_column(String(24), index=True)
    event: Mapped[str] = mapped_column(String(48))
    detail: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(80), default="本机用户")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class AssistantDraft(Base):
    __tablename__ = "assistant_drafts"
    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    fields: Mapped[dict[str, Any]] = mapped_column(JSON)
    proposal: Mapped[dict[str, Any]] = mapped_column(JSON)
    model_label: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def _migration_config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{DB_PATH}")
    return cfg


def init_db(seed: bool = True) -> None:
    """空库升级到 head；只有旧 records 的库先 stamp 0001 再升级。"""
    tables = set(inspect(engine).get_table_names())
    if "found_items" not in tables:
        cfg = _migration_config()
        if "records" in tables:
            command.stamp(cfg, "0001")
        command.upgrade(cfg, "head")
    if seed:
        seed_database()


def seed_database(force: bool = False) -> None:
    with SessionLocal() as db:
        existing = db.scalar(select(func.count()).select_from(FoundItem)) or 0
        if existing and not force:
            return
        if force:
            for model in (ClaimEvent, MatchCandidate, ActivityLog, LossReport, FoundItem, ShelfSlot, AssistantDraft):
                db.query(model).delete()
            db.commit()
        _seed_rows(db)
        db.commit()


def _seed_rows(db: Session) -> None:
    slots = [
        ("A-01", "A 区 · 前台", "前台 A-01", 1),
        ("A-02", "A 区 · 前台", "前台 A-02", 2),
        ("A-03", "A 区 · 前台", "前台 A-03", 3),
        ("A-04", "A 区 · 前台", "前台 A-04", 4),
        ("B-01", "B 区 · 二楼", "二楼 B-01", 5),
        ("B-02", "B 区 · 二楼", "二楼 B-02", 6),
        ("B-03", "B 区 · 二楼", "二楼 B-03", 7),
        ("B-04", "B 区 · 二楼", "二楼 B-04", 8),
        ("C-01", "C 区 · 阅览", "阅览 C-01", 9),
        ("C-02", "C 区 · 阅览", "阅览 C-02", 10),
        ("C-03", "C 区 · 阅览", "阅览 C-03", 11),
        ("C-04", "C 区 · 阅览", "阅览 C-04", 12),
    ]
    for slot_id, zone, label, position in slots:
        db.add(ShelfSlot(id=slot_id, zone=zone, label=label, position=position))

    items = [
        (
            "F-001",
            "A-01",
            "A 区 · 前台",
            "雨伞",
            "黑色",
            "黑色折叠伞，短柄",
            "2026-11-28T17:35:00+08:00",
            "一楼前台",
            "伞柄无贴纸",
            "林岚",
            "stored",
            None,
        ),
        (
            "F-002",
            "A-02",
            "A 区 · 前台",
            "雨伞",
            "黑色",
            "黑色折叠伞，短柄",
            "2026-11-28T17:42:00+08:00",
            "一楼前台",
            "伞柄有橙色小猫贴纸",
            "林岚",
            "reserved",
            "L-001",
        ),
        (
            "F-003",
            "B-01",
            "B 区 · 二楼",
            "保温杯",
            "白色",
            "白色保温杯，500ml",
            "2026-11-29T09:20:00+08:00",
            "二楼阅览区",
            "杯底刻 L.Y.",
            "周沐",
            "stored",
            None,
        ),
        (
            "F-004",
            "B-02",
            "B 区 · 二楼",
            "耳机",
            "灰色",
            "灰色无线耳机，带充电盒",
            "2026-11-29T10:10:00+08:00",
            "二楼自习区",
            "左耳壳有蓝色小点",
            "周沐",
            "stored",
            None,
        ),
        (
            "F-005",
            "C-01",
            "C 区 · 阅览",
            "钥匙",
            "银色",
            "银色钥匙串，三把钥匙",
            "2026-11-27T16:05:00+08:00",
            "阅览室入口",
            "绿色小鱼挂件",
            "陈禾",
            "stored",
            None,
        ),
        (
            "F-006",
            "C-02",
            "C 区 · 阅览",
            "围巾",
            "红色",
            "红色针织围巾，无品牌标",
            "2026-11-20T15:30:00+08:00",
            "阅览室沙发",
            "内侧缝有 W.L.",
            "陈禾",
            "returned",
            None,
        ),
        (
            "F-007",
            "A-03",
            "A 区 · 前台",
            "充电器",
            "黑色",
            "黑色 USB-C 充电器",
            "2026-11-29T18:10:00+08:00",
            "二楼靠窗座位",
            "插头侧面写 2019",
            "周沐",
            "stored",
            None,
        ),
        (
            "F-008",
            "A-04",
            "A 区 · 前台",
            "笔记本",
            "蓝色",
            "蓝色 A5 笔记本，线圈装",
            "2026-11-30T08:45:00+08:00",
            "一楼前台",
            "扉页写 2026 计划",
            "林岚",
            "stored",
            None,
        ),
    ]
    for row in items:
        item_id, slot_id, zone, category, color, note, found_at, place, private, finder, status, reserved = row
        db.add(
            FoundItem(
                id=item_id,
                slot_id=slot_id,
                zone=zone,
                category=category,
                color=color,
                public_note=note,
                found_at=found_at,
                found_place=place,
                private_feature=private,
                finder_name=finder,
                status=status,
                reserved_for=reserved,
                revision=1,
                created_at=found_at,
                updated_at=found_at,
            )
        )

    seed_reports = [
        (
            "L-001",
            "林岚",
            "138****0201",
            "雨伞",
            "黑色",
            "一楼前台",
            "2026-11-28T17:00:00+08:00",
            "2026-11-28T18:00:00+08:00",
            "伞柄有橙色小猫贴纸",
            "ready",
            "2026-11-28T18:20:00+08:00",
        ),
        (
            "L-002",
            "周沐",
            "139****0312",
            "保温杯",
            "白色",
            "二楼阅览区",
            "2026-11-29T09:00:00+08:00",
            "2026-11-29T10:00:00+08:00",
            "杯底刻 L.Y.",
            "open",
            "2026-11-29T10:30:00+08:00",
        ),
        (
            "L-003",
            "陈禾",
            "137****0418",
            "围巾",
            "红色",
            "阅览室",
            "2026-11-20T15:00:00+08:00",
            "2026-11-20T16:00:00+08:00",
            "内侧缝有 W.L.",
            "closed",
            "2026-11-20T16:10:00+08:00",
        ),
        (
            "L-004",
            "许知",
            "136****0520",
            "雨伞",
            "黑色",
            "一楼前台",
            "2026-11-28T17:00:00+08:00",
            "2026-11-28T18:00:00+08:00",
            "伞柄没有贴纸",
            "open",
            "2026-11-29T08:40:00+08:00",
        ),
        (
            "L-005",
            "唐宁",
            "135****0630",
            "充电器",
            "黑色",
            "二楼",
            "2026-11-29T17:30:00+08:00",
            "2026-11-29T18:30:00+08:00",
            "插头侧面写 2019",
            "open",
            "2026-11-29T19:00:00+08:00",
        ),
        (
            "L-006",
            "顾言",
            "134****0741",
            "笔记本",
            "蓝色",
            "一楼前台",
            "2026-11-30T08:00:00+08:00",
            "2026-11-30T09:00:00+08:00",
            "扉页写 2026 计划",
            "open",
            "2026-11-30T09:10:00+08:00",
        ),
    ]
    for report_row in seed_reports:
        (rid, name, contact, category, color, place, start, end, private, status, created) = report_row
        db.add(
            LossReport(
                id=rid,
                reporter_name=name,
                reporter_contact=contact,
                category=category,
                color=color,
                place=place,
                window_start=start,
                window_end=end,
                private_feature=private,
                status=status,
                revision=1,
                created_at=created,
                updated_at=created,
            )
        )

    item_map = {row[0]: row for row in items}
    report_map = {row[0]: row for row in seed_reports}
    seed_candidates = [
        (
            "M-001",
            "L-001",
            "F-001",
            "mismatch",
            "rejected",
            "伞柄没有贴纸，和报告不符",
            "小米",
            "2026-11-28T18:25:00+08:00",
        ),
        ("M-002", "L-001", "F-002", "match", "verified", "橙色小猫贴纸位置一致", "小米", "2026-11-28T18:25:00+08:00"),
        ("M-003", "L-002", "F-003", "pending", "open", "", "", ""),
        ("M-004", "L-003", "F-006", "match", "closed", "已按旧报告完成交割", "小米", "2026-11-20T16:20:00+08:00"),
        ("M-005", "L-004", "F-001", "pending", "open", "", "", ""),
        ("M-006", "L-005", "F-007", "pending", "open", "", "", ""),
        ("M-007", "L-006", "F-008", "pending", "open", "", "", ""),
        ("M-008", "L-004", "F-002", "pending", "open", "物品已被另一份报告预占", "", ""),
    ]
    for cid, rid, iid, private, status, note, actor, verified_at in seed_candidates:
        item = _item_dict_from_row(item_map[iid])
        report = _report_dict_from_row(report_map[rid])
        summary = public_match(item, report)
        db.add(
            MatchCandidate(
                id=cid,
                report_id=rid,
                item_id=iid,
                public_summary=summary,
                private_result=private,
                status=status,
                note=note,
                verified_by=actor,
                verified_at=verified_at,
                revision=1,
                created_at=report_map[rid][10],
                updated_at=verified_at or report_map[rid][10],
            )
        )

    db.add(
        ClaimEvent(
            id="CL-2026-001",
            receipt_no="LS-2026-001",
            candidate_id="M-004",
            item_id="F-006",
            report_id="L-003",
            handover_to="陈禾",
            handover_by="小米",
            handover_at="2026-11-20T16:20:00+08:00",
            verification_note="内侧 W.L. 与报告一致",
            note="旧报告交割完成；该物品不可重复认领",
            created_at="2026-11-20T16:20:00+08:00",
        )
    )
    events = [
        ("item", "F-002", "reserved", "私有特征核验一致，为 L-001 预占", "小米", "2026-11-28T18:25:00+08:00"),
        ("item", "F-001", "rejected_match", "与 L-001 私有特征不符，保留在柜", "小米", "2026-11-28T18:25:00+08:00"),
        ("item", "F-006", "returned", "L-003 已完成交割，旧候选关闭", "小米", "2026-11-20T16:20:00+08:00"),
        ("report", "L-001", "ready", "至少一项候选私有特征已核验一致", "小米", "2026-11-28T18:25:00+08:00"),
    ]
    for object_type, object_id, event, detail, actor, created in events:
        db.add(
            ActivityLog(
                object_type=object_type,
                object_id=object_id,
                event=event,
                detail=detail,
                actor=actor,
                created_at=created,
            )
        )


def _item_dict_from_row(row: tuple[Any, ...]) -> dict[str, Any]:
    keys = (
        "id",
        "slot_id",
        "zone",
        "category",
        "color",
        "public_note",
        "found_at",
        "found_place",
        "private_feature",
        "finder_name",
        "status",
        "reserved_for",
    )
    return dict(zip(keys, row))


def _report_dict_from_row(row: tuple[Any, ...]) -> dict[str, Any]:
    keys = (
        "id",
        "reporter_name",
        "reporter_contact",
        "category",
        "color",
        "place",
        "window_start",
        "window_end",
        "private_feature",
        "status",
        "created_at",
    )
    return dict(zip(keys, row))


def reset_database() -> None:
    """只给显式的 seed/reset 命令使用；不会在 Web 请求里调用。"""
    Base.metadata.drop_all(engine)
    cfg = _migration_config()
    command.stamp(cfg, "base")
    command.upgrade(cfg, "head")
    seed_database()


def _row_to_item(row: FoundItem) -> dict[str, Any]:
    return {
        "id": row.id,
        "slot_id": row.slot_id,
        "zone": row.zone,
        "category": row.category,
        "color": row.color,
        "public_note": row.public_note,
        "found_at": row.found_at,
        "found_place": row.found_place,
        "private_feature": row.private_feature,
        "finder_name": row.finder_name,
        "photo_path": row.photo_path,
        "status": row.status,
        "reserved_for": row.reserved_for,
        "revision": row.revision,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _row_to_report(row: LossReport) -> dict[str, Any]:
    return {
        "id": row.id,
        "reporter_name": row.reporter_name,
        "reporter_contact": row.reporter_contact,
        "category": row.category,
        "color": row.color,
        "place": row.place,
        "public_note": row.public_note,
        "window_start": row.window_start,
        "window_end": row.window_end,
        "private_feature": row.private_feature,
        "status": row.status,
        "revision": row.revision,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _row_to_candidate(row: MatchCandidate) -> dict[str, Any]:
    return {
        "id": row.id,
        "report_id": row.report_id,
        "item_id": row.item_id,
        "public_summary": row.public_summary or {},
        "private_result": row.private_result,
        "status": row.status,
        "note": row.note,
        "verified_by": row.verified_by,
        "verified_at": row.verified_at,
        "revision": row.revision,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _row_to_claim(row: ClaimEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "receipt_no": row.receipt_no,
        "candidate_id": row.candidate_id,
        "item_id": row.item_id,
        "report_id": row.report_id,
        "handover_to": row.handover_to,
        "handover_by": row.handover_by,
        "handover_at": row.handover_at,
        "verification_note": row.verification_note,
        "note": row.note,
        "created_at": row.created_at,
    }


def _activity(db: Session, object_type: str, object_id: str, event: str, detail: str, actor: str) -> None:
    db.add(
        ActivityLog(
            object_type=object_type, object_id=object_id, event=event, detail=detail, actor=actor, created_at=now_iso()
        )
    )


def _next_id(prefix: str, db: Session, model: Any) -> str:
    while True:
        value = f"{prefix}-{uuid4().hex[:8].upper()}"
        if db.get(model, value) is None:
            return value


def _ensure_slot_available(db: Session, slot_id: str, exclude_item: str = "") -> ShelfSlot:
    slot = db.get(ShelfSlot, slot_id)
    if slot is None:
        raise DomainError(f"柜格 {slot_id} 不存在")
    active = db.scalars(
        select(FoundItem).where(
            FoundItem.slot_id == slot_id,
            FoundItem.status.in_(("stored", "reserved")),
            FoundItem.id != exclude_item,
        )
    ).first()
    if active is not None:
        raise DomainError(f"柜格 {slot_id} 已被 {active.id} 占用")
    return slot


def list_slots() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(ShelfSlot).order_by(ShelfSlot.position, ShelfSlot.id)).all()
        return [{"id": row.id, "zone": row.zone, "label": row.label, "position": row.position} for row in rows]


def list_items(include_returned: bool = True) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        query = select(FoundItem).order_by(FoundItem.slot_id)
        if not include_returned:
            query = query.where(FoundItem.status != "returned")
        return [_row_to_item(row) for row in db.scalars(query).all()]


def get_item(item_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        row = db.get(FoundItem, item_id)
        return _row_to_item(row) if row else None


def create_item(fields: dict[str, Any], actor: str = "本机用户") -> dict[str, Any]:
    required = ("slot_id", "category", "color", "found_at", "found_place", "private_feature")
    missing = [name for name in required if not str(fields.get(name, "")).strip()]
    if missing:
        raise DomainError("缺少必填项：" + "、".join(missing))
    for field in ("found_at",):
        parse_dt(fields.get(field), "拾到时间")
    with SessionLocal.begin() as db:
        slot = _ensure_slot_available(db, str(fields["slot_id"]))
        item_id = _next_id("F", db, FoundItem)
        row = FoundItem(
            id=item_id,
            slot_id=slot.id,
            zone=slot.zone,
            category=str(fields["category"]).strip(),
            color=str(fields["color"]).strip(),
            public_note=str(fields.get("public_note", "")).strip(),
            found_at=str(fields["found_at"]).strip(),
            found_place=str(fields["found_place"]).strip(),
            private_feature=str(fields["private_feature"]).strip(),
            finder_name=str(fields.get("finder_name", "")).strip(),
            photo_path=str(fields.get("photo_path", "")).strip(),
            status="stored",
            revision=1,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        db.add(row)
        _activity(db, "item", item_id, "created", f"登记到 {slot.id}；公开字段：{row.category}/{row.color}", actor)
    return get_item(item_id)  # type: ignore[return-value]


def update_item(item_id: str, fields: dict[str, Any], base_revision: int, actor: str = "本机用户") -> dict[str, Any]:
    with SessionLocal.begin() as db:
        row = db.get(FoundItem, item_id)
        if row is None:
            raise NotFound("物品不存在")
        if row.revision != base_revision:
            raise RevisionConflict(f"物品已被修改，当前版本为 {row.revision}")
        slot = _ensure_slot_available(db, str(fields.get("slot_id") or row.slot_id), exclude_item=item_id)
        if str(fields.get("found_at", row.found_at)).strip():
            parse_dt(fields.get("found_at", row.found_at), "拾到时间")
        values = {
            "slot_id": slot.id,
            "zone": slot.zone,
            "category": str(fields.get("category", row.category)).strip(),
            "color": str(fields.get("color", row.color)).strip(),
            "public_note": str(fields.get("public_note", row.public_note)).strip(),
            "found_at": str(fields.get("found_at", row.found_at)).strip(),
            "found_place": str(fields.get("found_place", row.found_place)).strip(),
            "private_feature": str(fields.get("private_feature", row.private_feature)).strip(),
            "finder_name": str(fields.get("finder_name", row.finder_name)).strip(),
            "photo_path": str(fields.get("photo_path", row.photo_path)).strip(),
            "revision": row.revision + 1,
            "updated_at": now_iso(),
        }
        if not values["private_feature"]:
            raise DomainError("私有特征不能为空；它用于交割核验")
        stmt = update(FoundItem).where(FoundItem.id == item_id, FoundItem.revision == base_revision).values(**values)
        result = db.execute(stmt)
        if getattr(result, "rowcount", 0) != 1:
            raise RevisionConflict("物品已被修改，请刷新后重试")
        _activity(
            db, "item", item_id, "updated", f"工作人员更新了物品信息，版本 {base_revision} → {base_revision + 1}", actor
        )
    return get_item(item_id)  # type: ignore[return-value]


def list_reports() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(LossReport).order_by(LossReport.created_at.desc())).all()
        return [_row_to_report(row) for row in rows]


def get_report(report_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        row = db.get(LossReport, report_id)
        return _row_to_report(row) if row else None


def create_report(fields: dict[str, Any], actor: str = "本机用户") -> dict[str, Any]:
    required = ("reporter_name", "category", "color", "place", "window_start", "window_end", "private_feature")
    missing = [name for name in required if not str(fields.get(name, "")).strip()]
    if missing:
        raise DomainError("缺少必填项：" + "、".join(missing))
    start = parse_dt(fields["window_start"], "时间窗开始")
    end = parse_dt(fields["window_end"], "时间窗结束")
    if end < start:
        raise DomainError("时间窗结束不能早于开始")
    with SessionLocal.begin() as db:
        report_id = _next_id("L", db, LossReport)
        report = LossReport(
            id=report_id,
            reporter_name=str(fields["reporter_name"]).strip(),
            reporter_contact=str(fields.get("reporter_contact", "")).strip(),
            category=str(fields["category"]).strip(),
            color=str(fields["color"]).strip(),
            place=str(fields["place"]).strip(),
            public_note=str(fields.get("public_note", "")).strip(),
            window_start=start.isoformat(timespec="minutes"),
            window_end=end.isoformat(timespec="minutes"),
            private_feature=str(fields["private_feature"]).strip(),
            status="open",
            revision=1,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        db.add(report)
        db.flush()
        # 只使用类别和颜色都吻合的在柜物品；返回已交割的历史不进入新候选。
        items = db.scalars(select(FoundItem).where(FoundItem.status != "returned").order_by(FoundItem.slot_id)).all()
        report_dict = _row_to_report(report)
        count = 0
        for item in items:
            summary = public_match(_row_to_item(item), report_dict)
            if not summary["eligible"]:
                continue
            candidate_id = _next_id("M", db, MatchCandidate)
            db.add(
                MatchCandidate(
                    id=candidate_id,
                    report_id=report_id,
                    item_id=item.id,
                    public_summary=summary,
                    private_result="pending",
                    status="open",
                    revision=1,
                    created_at=now_iso(),
                    updated_at=now_iso(),
                )
            )
            count += 1
        _activity(db, "report", report_id, "created", f"建立失物报告，生成 {count} 个公开候选", actor)
    return get_report(report_id)  # type: ignore[return-value]


def update_report(
    report_id: str, fields: dict[str, Any], base_revision: int, actor: str = "本机用户"
) -> dict[str, Any]:
    with SessionLocal.begin() as db:
        row = db.get(LossReport, report_id)
        if row is None:
            raise NotFound("失物报告不存在")
        if row.revision != base_revision:
            raise RevisionConflict(f"报告已被修改，当前版本为 {row.revision}")
        start = parse_dt(fields.get("window_start", row.window_start), "时间窗开始")
        end = parse_dt(fields.get("window_end", row.window_end), "时间窗结束")
        if end < start:
            raise DomainError("时间窗结束不能早于开始")
        values = {
            "reporter_name": str(fields.get("reporter_name", row.reporter_name)).strip(),
            "reporter_contact": str(fields.get("reporter_contact", row.reporter_contact)).strip(),
            "category": str(fields.get("category", row.category)).strip(),
            "color": str(fields.get("color", row.color)).strip(),
            "place": str(fields.get("place", row.place)).strip(),
            "public_note": str(fields.get("public_note", row.public_note)).strip(),
            "window_start": start.isoformat(timespec="minutes"),
            "window_end": end.isoformat(timespec="minutes"),
            "private_feature": str(fields.get("private_feature", row.private_feature)).strip(),
            "revision": row.revision + 1,
            "updated_at": now_iso(),
        }
        result = db.execute(
            update(LossReport).where(LossReport.id == report_id, LossReport.revision == base_revision).values(**values)
        )
        if getattr(result, "rowcount", 0) != 1:
            raise RevisionConflict("报告已被修改，请刷新后重试")
        _activity(db, "report", report_id, "updated", f"报告更新，版本 {base_revision} → {base_revision + 1}", actor)
    return get_report(report_id)  # type: ignore[return-value]


def list_candidates(report_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(MatchCandidate)
            .where(MatchCandidate.report_id == report_id)
            .order_by(MatchCandidate.created_at, MatchCandidate.id)
        ).all()
        out = []
        for row in rows:
            item = db.get(FoundItem, row.item_id)
            out.append({**_row_to_candidate(row), "item": _row_to_item(item) if item else None})
        return out


def get_candidate(candidate_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        row = db.get(MatchCandidate, candidate_id)
        if row is None:
            return None
        item = db.get(FoundItem, row.item_id)
        report = db.get(LossReport, row.report_id)
        return {
            **_row_to_candidate(row),
            "item": _row_to_item(item) if item else None,
            "report": _row_to_report(report) if report else None,
        }


def refresh_candidates(report_id: str, actor: str = "本机用户") -> int:
    with SessionLocal.begin() as db:
        report = db.get(LossReport, report_id)
        if report is None:
            raise NotFound("失物报告不存在")
        if report.status == "closed":
            raise DomainError("已关闭的报告不能重新生成候选")
        existing = set(db.scalars(select(MatchCandidate.item_id).where(MatchCandidate.report_id == report_id)).all())
        added = 0
        report_dict = _row_to_report(report)
        for item in db.scalars(select(FoundItem).where(FoundItem.status != "returned")):
            if item.id in existing:
                continue
            summary = public_match(_row_to_item(item), report_dict)
            if not summary["eligible"]:
                continue
            db.add(
                MatchCandidate(
                    id=_next_id("M", db, MatchCandidate),
                    report_id=report_id,
                    item_id=item.id,
                    public_summary=summary,
                    private_result="pending",
                    status="open",
                    revision=1,
                    created_at=now_iso(),
                    updated_at=now_iso(),
                )
            )
            added += 1
        if added:
            _activity(db, "report", report_id, "refreshed", f"补充 {added} 个公开候选", actor)
    return added


def verify_candidate(candidate_id: str, result: str, note: str, actor: str, base_revision: int) -> dict[str, Any]:
    if result not in ("match", "mismatch"):
        raise DomainError("核验结论只能是 match 或 mismatch")
    with SessionLocal.begin() as db:
        candidate = db.get(MatchCandidate, candidate_id)
        if candidate is None:
            raise NotFound("候选不存在")
        if candidate.revision != base_revision:
            raise RevisionConflict(f"候选已被修改，当前版本为 {candidate.revision}")
        if candidate.status in ("claimed", "closed"):
            raise DomainError("该候选已经结束，不能重新核验")
        item = db.get(FoundItem, candidate.item_id)
        report = db.get(LossReport, candidate.report_id)
        if item is None or report is None:
            raise NotFound("候选关联的物品或报告不存在")
        if item.status == "returned":
            raise DomainError("物品已经交割，旧候选不能重复认领")
        if item.status == "reserved" and item.reserved_for not in (None, report.id):
            raise DomainError(f"物品已被另一份报告 {item.reserved_for} 预占")
        if report.status == "closed":
            raise DomainError("报告已经关闭，不能再核验")
        verified_at = now_iso()
        if result == "match":
            new_item_status = "reserved"
            new_item_revision = (
                item.revision if item.status == "reserved" and item.reserved_for == report.id else item.revision + 1
            )
            item_values = {
                "status": new_item_status,
                "reserved_for": report.id,
                "revision": new_item_revision,
                "updated_at": verified_at,
            }
            db.execute(update(FoundItem).where(FoundItem.id == item.id).values(**item_values))
            report_status = "ready"
            detail = f"候选 {candidate.id} 私有特征核验一致，物品为 {report.id} 预占"
        else:
            report_status = "open"
            if item.status == "reserved" and item.reserved_for == report.id:
                other = db.scalars(
                    select(MatchCandidate).where(
                        MatchCandidate.report_id == report.id,
                        MatchCandidate.id != candidate.id,
                        MatchCandidate.status == "verified",
                    )
                ).first()
                if other is None:
                    db.execute(
                        update(FoundItem)
                        .where(FoundItem.id == item.id)
                        .values(
                            status="stored",
                            reserved_for=None,
                            revision=item.revision + 1,
                            updated_at=verified_at,
                        )
                    )
            detail = f"候选 {candidate.id} 私有特征不符，已排除"
        candidate_result = db.execute(
            update(MatchCandidate)
            .where(MatchCandidate.id == candidate_id, MatchCandidate.revision == base_revision)
            .values(
                private_result=result,
                status="verified" if result == "match" else "rejected",
                note=note.strip(),
                verified_by=actor,
                verified_at=verified_at,
                revision=base_revision + 1,
                updated_at=verified_at,
            )
        )
        if getattr(candidate_result, "rowcount", 0) != 1:
            raise RevisionConflict("候选已被修改，请刷新后重试")
        db.execute(
            update(LossReport)
            .where(LossReport.id == report.id)
            .values(
                status=report_status,
                revision=report.revision + 1,
                updated_at=verified_at,
            )
        )
        _activity(db, "candidate", candidate_id, result, detail, actor)
        _activity(db, "report", report.id, "verified", detail, actor)
    return get_candidate(candidate_id)  # type: ignore[return-value]


def _next_receipt(db: Session) -> str:
    count = db.scalar(select(func.count()).select_from(ClaimEvent)) or 0
    for number in range(count + 1, count + 50):
        receipt = f"LS-2026-{number:03d}"
        if db.scalar(select(func.count()).select_from(ClaimEvent).where(ClaimEvent.receipt_no == receipt)) == 0:
            return receipt
    return f"LS-2026-{uuid4().hex[:6].upper()}"


def handover(candidate_id: str, handover_to: str, handover_by: str, note: str, base_revision: int) -> dict[str, Any]:
    if not handover_to.strip() or not handover_by.strip():
        raise DomainError("交割对象和经办人都不能为空")
    with SessionLocal.begin() as db:
        candidate = db.get(MatchCandidate, candidate_id)
        if candidate is None:
            raise NotFound("候选不存在")
        if candidate.revision != base_revision:
            raise RevisionConflict(f"候选已被修改，当前版本为 {candidate.revision}")
        item = db.get(FoundItem, candidate.item_id)
        report = db.get(LossReport, candidate.report_id)
        if item is None or report is None:
            raise NotFound("候选关联的物品或报告不存在")
        if candidate.status == "claimed":
            raise DomainError("该候选已经生成交割记录")
        if candidate.status != "verified" or candidate.private_result != "match":
            raise DomainError("私有特征核验一致后才能交割")
        if item.status == "returned":
            raise DomainError("该物品已经交割，旧候选不能重复认领")
        if item.status == "reserved" and item.reserved_for != report.id:
            raise DomainError("物品被另一份报告预占，不能交割")
        if report.status == "closed":
            raise DomainError("报告已经关闭")
        handover_at = now_iso()
        claim_id = _next_id("CL", db, ClaimEvent)
        receipt_no = _next_receipt(db)
        claim = ClaimEvent(
            id=claim_id,
            receipt_no=receipt_no,
            candidate_id=candidate.id,
            item_id=item.id,
            report_id=report.id,
            handover_to=handover_to.strip(),
            handover_by=handover_by.strip(),
            handover_at=handover_at,
            verification_note=candidate.note,
            note=note.strip(),
            created_at=handover_at,
        )
        db.add(claim)
        db.execute(
            update(FoundItem)
            .where(FoundItem.id == item.id)
            .values(
                status="returned",
                reserved_for=None,
                revision=item.revision + 1,
                updated_at=handover_at,
            )
        )
        db.execute(
            update(MatchCandidate)
            .where(MatchCandidate.id == candidate.id)
            .values(
                status="claimed",
                revision=candidate.revision + 1,
                updated_at=handover_at,
            )
        )
        # 同一报告的其余候选必须关闭，旧页面不能再次认领。
        db.execute(
            update(MatchCandidate)
            .where(
                MatchCandidate.report_id == report.id,
                MatchCandidate.id != candidate.id,
                MatchCandidate.status.in_(("open", "verified")),
            )
            .values(status="closed", updated_at=handover_at)
        )
        db.execute(
            update(LossReport)
            .where(LossReport.id == report.id)
            .values(
                status="closed",
                revision=report.revision + 1,
                updated_at=handover_at,
            )
        )
        _activity(db, "claim", claim_id, "returned", f"{item.id} 交割给 {handover_to}；{receipt_no}", handover_by)
        _activity(db, "item", item.id, "returned", f"交割单 {receipt_no}；经办 {handover_by}", handover_by)
    return get_claim(claim_id)  # type: ignore[return-value]


def list_claims(limit: int = 50) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(select(ClaimEvent).order_by(ClaimEvent.handover_at.desc()).limit(limit)).all()
        return [_row_to_claim(row) for row in rows]


def get_claim(claim_id: str) -> dict[str, Any] | None:
    with SessionLocal() as db:
        row = db.get(ClaimEvent, claim_id)
        if row is None:
            return None
        item = db.get(FoundItem, row.item_id)
        report = db.get(LossReport, row.report_id)
        return {
            **_row_to_claim(row),
            "item": _row_to_item(item) if item else None,
            "report": _row_to_report(report) if report else None,
        }


def activity_for(object_type: str, object_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(ActivityLog)
            .where(ActivityLog.object_type == object_type, ActivityLog.object_id == object_id)
            .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
        ).all()
        return [
            {"id": row.id, "event": row.event, "detail": row.detail, "actor": row.actor, "created_at": row.created_at}
            for row in rows
        ]


def workbench_data() -> dict[str, Any]:
    items = list_items(include_returned=True)
    slots = list_slots()
    reports = list_reports()
    active = [i for i in items if i["status"] != "returned"]
    occupied = {i["slot_id"]: i for i in active}
    grid = []
    for slot in slots:
        item = occupied.get(slot["id"])
        grid.append({**slot, "item": item})
    candidates = []
    for report in reports:
        rows = list_candidates(report["id"])
        if report["status"] == "closed":
            continue
        candidates.append({**report, "candidates": rows, "pending": len([c for c in rows if c["status"] == "open"])})
    candidates.sort(key=lambda r: (0 if r["status"] == "ready" else 1, r["created_at"]))
    claims = list_claims(4)
    return {
        "items": items,
        "active_items": active,
        "slots": grid,
        "reports": reports,
        "action_reports": candidates,
        "claims": claims,
        "counts": {
            "active": len(active),
            "stored": len([i for i in items if i["status"] == "stored"]),
            "reserved": len([i for i in items if i["status"] == "reserved"]),
            "returned": len([i for i in items if i["status"] == "returned"]),
            "reports_open": len([r for r in reports if r["status"] == "open"]),
            "reports_ready": len([r for r in reports if r["status"] == "ready"]),
            "reports_closed": len([r for r in reports if r["status"] == "closed"]),
            "pending_candidates": sum(
                len([c for c in list_candidates(r["id"]) if c["status"] == "open"]) for r in reports
            ),
            "slots": len(slots),
        },
    }


def health() -> dict[str, Any]:
    with SessionLocal() as db:
        return {
            "status": "ok",
            "version": "0.1.10",
            "items": db.scalar(select(func.count()).select_from(FoundItem)) or 0,
            "reports": db.scalar(select(func.count()).select_from(LossReport)) or 0,
            "candidates": db.scalar(select(func.count()).select_from(MatchCandidate)) or 0,
            "claims": db.scalar(select(func.count()).select_from(ClaimEvent)) or 0,
        }


class ReviewConflict(RevisionConflict):
    """复核备忘录已被其他会话保存；带上当前版本回填。"""

    def __init__(self, current: int) -> None:
        super().__init__(f"复核备忘录已被修改，当前版本为 {current}")
        self.current = current


class SqlStore:
    """旧版 records 兼容层和 AI 草稿读写。"""

    def save(self, kind: str, status: str, fields: dict[str, Any], result: dict[str, Any], record_id: str) -> str:
        with SessionLocal.begin() as db:
            if db.get(Record, record_id) is not None:
                return record_id
            db.add(Record(id=record_id, kind=kind, status=status, fields=fields, result=result))
        return record_id

    def get(self, record_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Record, record_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "kind": row.kind,
                "status": row.status,
                "fields": row.fields,
                "result": row.result,
                "created_at": row.created_at.isoformat(),
            }

    def list(self, kind: str, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rows = db.scalars(
                select(Record).where(Record.kind == kind).order_by(Record.created_at.desc()).limit(limit)
            ).all()
            return [
                {
                    "id": r.id,
                    "status": r.status,
                    "summary": r.result.get("summary", ""),
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def save_draft(self, text: str, fields: dict[str, Any], proposal: dict[str, Any], model_label: str = "") -> str:
        with SessionLocal.begin() as db:
            draft_id = _next_id("D", db, AssistantDraft)
            db.add(
                AssistantDraft(
                    id=draft_id,
                    text=text,
                    fields=fields,
                    proposal=proposal,
                    model_label=model_label,
                    status="draft",
                    created_at=now_iso(),
                )
            )
        return draft_id

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(AssistantDraft, draft_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "text": row.text,
                "fields": row.fields,
                "proposal": row.proposal,
                "model_label": row.model_label,
                "created_at": row.created_at,
            }

    def save_photo(self, item_id: str, content: bytes, suffix: str) -> str:
        PHOTO_DIR.mkdir(parents=True, exist_ok=True)
        target = PHOTO_DIR / f"{item_id}{suffix}"
        target.write_bytes(content)
        return f"photos/{target.name}"

    def save_review(self, result: dict[str, Any]) -> str:
        review_id = result.get("review_id") or _next_id("RV", SessionLocal(), Record)
        result["review_id"] = review_id
        result["revision"] = 1
        fields = {"source_report_id": result.get("source_report_id", "")}
        with SessionLocal.begin() as db:
            if db.get(Record, review_id) is not None:
                return review_id
            db.add(Record(id=review_id, kind="lost-review", status="ok", fields=fields, result=result))
        return review_id

    def get_review(self, review_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Record, review_id)
            if row is None or row.kind != "lost-review":
                return None
            result = dict(row.result or {})
            result["revision"] = int(result.get("revision", 1))
            return {
                "id": row.id,
                "fields": row.fields,
                "result": result,
                "revision": result["revision"],
                "created_at": row.created_at.isoformat(),
            }

    def update_review(self, review_id: str, expected_revision: int, memo_body: str, edited_at: str) -> dict[str, Any]:
        with SessionLocal.begin() as db:
            row = db.get(Record, review_id)
            if row is None or row.kind != "lost-review":
                raise NotFound("复核记录不存在")
            result = dict(row.result or {})
            current = int(result.get("revision", 1))
            if int(expected_revision) != current:
                raise ReviewConflict(current)
            memo = dict(result.get("memo") or {})
            memo["body"] = memo_body
            memo["edited_at"] = edited_at
            result["memo"] = memo
            result["revision"] = current + 1
            changed = cast(CursorResult[Any], db.execute(
                update(Record)
                .where(
                    Record.id == review_id,
                    Record.kind == "lost-review",
                    Record.result["revision"].as_integer() == current,
                )
                .values(result=result, updated_at=datetime.now(timezone.utc))
            ))
            if changed.rowcount != 1:
                fresh = db.get(Record, review_id)
                latest = int(dict(fresh.result or {}).get("revision", 1)) if fresh is not None else current
                raise ReviewConflict(latest)
            return {"id": review_id, "result": result, "revision": current + 1}


store = SqlStore()

__all__ = [
    "ActivityLog",
    "AssistantDraft",
    "Base",
    "ClaimEvent",
    "DB_PATH",
    "FoundItem",
    "LossReport",
    "MatchCandidate",
    "Record",
    "ShelfSlot",
    "SqlStore",
    "activity_for",
    "create_item",
    "create_report",
    "engine",
    "get_candidate",
    "get_claim",
    "get_item",
    "get_report",
    "handover",
    "health",
    "init_db",
    "list_candidates",
    "list_claims",
    "list_items",
    "list_reports",
    "list_slots",
    "now_iso",
    "refresh_candidates",
    "reset_database",
    "seed_database",
    "store",
    "update_item",
    "update_report",
    "verify_candidate",
    "workbench_data",
]
