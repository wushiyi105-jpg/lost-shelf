"""FastAPI + Jinja 页面装配：失物柜工作台、公开货架和交割记录。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from lost_shelf.adapters import db as repo
from lost_shelf.adapters.model_api import OpenAICompatibleClient
from lost_shelf.app import review_task
from lost_shelf.app.ai_review import review_markdown
from lost_shelf.app.assistant import generate_draft, prepare_public_text
from lost_shelf.app.service import (
    build_exports,
    claim_detail,
    doctor,
    execute,
    item_detail,
    public_shelf,
    report_detail,
    workbench,
)
from lost_shelf.domain._base import DomainError, NotFound, RevisionConflict
from lost_shelf.domain.shelf import (
    STATUS_LABELS,
    handover_block_reason,
    item_public_view,
)
from lost_shelf.iface.config import PRODUCT
from lost_shelf.iface.settings_store import SettingsError, SettingsStore
from lost_shelf.ports.model_client import ModelClient, ModelError

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_PATH = ROOT / "data" / "settings.json"
EXPORT_DIR = ROOT / "data" / "exports"
SLUG = PRODUCT.get("slug") or PRODUCT.get("repo") or "lost-shelf"
settings_store = SettingsStore(SETTINGS_PATH)
TEMPLATES = Jinja2Templates(directory=str(ROOT / "templates"))
TEMPLATES.env.globals["config_fingerprint"] = (
    lambda: review_task.config_fingerprint(settings_store.ai_config() or {})
)
TEMPLATES.env.globals["current_destination"] = lambda: review_task.destination_label(settings_store.ai_config() or {})
TEMPLATES.env.globals["current_model"] = lambda: (settings_store.ai_config() or {}).get("model", "")
TEMPLATES.env.globals["p"] = PRODUCT
try:
    _dist_version = __import__("importlib.metadata", fromlist=["version"]).version
    PRODUCT["version"] = _dist_version(PRODUCT.get("slug") or PRODUCT["name"].lower())
except Exception:
    pass
TEMPLATES.env.filters["status_label"] = lambda value: STATUS_LABELS.get(str(value), str(value))
TEMPLATES.env.filters["short_dt"] = lambda value: str(value or "").replace("T", " ")[:16]

app = FastAPI(title=PRODUCT["name"], version=PRODUCT["version"])
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
repo.init_db()


def load_settings() -> dict[str, Any]:
    return settings_store.read()


def actor_name() -> str:
    return str(settings_store.read().get("display_name") or "本机用户")


def _render_error(request: Request, message: str, status_code: int, back_url: str = "/app") -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "error.html",
        {"message": message, "back_url": back_url, "status_code": status_code},
        status_code=status_code,
    )


def _not_found(request: Request, message: str = "没有找到这条记录") -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, "404.html", {"message": message}, status_code=404)


def _conflict(request: Request, message: str, back_url: str = "/app") -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "409.html",
        {"message": message, "back_url": back_url},
        status_code=409,
    )


def _item_fields(form: dict[str, Any], *, include_photo: str = "") -> dict[str, str]:
    return {
        "slot_id": str(form.get("slot_id", "")).strip(),
        "category": str(form.get("category", "")).strip(),
        "color": str(form.get("color", "")).strip(),
        "public_note": str(form.get("public_note", "")).strip(),
        "found_at": str(form.get("found_at", "")).strip(),
        "found_place": str(form.get("found_place", "")).strip(),
        "private_feature": str(form.get("private_feature", "")).strip(),
        "finder_name": str(form.get("finder_name", "")).strip(),
        "photo_path": include_photo,
    }


def _report_fields(form: dict[str, Any]) -> dict[str, str]:
    return {
        "reporter_name": str(form.get("reporter_name", "")).strip(),
        "reporter_contact": str(form.get("reporter_contact", "")).strip(),
        "category": str(form.get("category", "")).strip(),
        "color": str(form.get("color", "")).strip(),
        "place": str(form.get("place", "")).strip(),
        "public_note": str(form.get("public_note", "")).strip(),
        "window_start": str(form.get("window_start", "")).strip(),
        "window_end": str(form.get("window_end", "")).strip(),
        "private_feature": str(form.get("private_feature", "")).strip(),
    }


async def _photo_bytes(upload: UploadFile | None) -> tuple[bytes, str]:
    if upload is None or not upload.filename:
        return b"", ""
    content = await upload.read()
    if len(content) > 3 * 1024 * 1024:
        raise DomainError("照片不能超过 3 MB")
    if content.startswith(b"\xff\xd8\xff"):
        suffix = ".jpg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        suffix = ".png"
    elif content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        suffix = ".webp"
    else:
        raise DomainError("只接受 JPEG、PNG 或 WebP 照片")
    return content, suffix


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    data = workbench()
    sample = [item_public_view(item) for item in data["active_items"][:4]]
    return TEMPLATES.TemplateResponse(request, "landing.html", {"data": data, "sample": sample})


@app.get("/shelf", response_class=HTMLResponse)
def shelf_public(request: Request):
    data = public_shelf()
    items = [item_public_view(item) for item in data["items"]]
    return TEMPLATES.TemplateResponse(request, "shelf_public.html", {"items": items, "counts": data["counts"]})


@app.get("/app", response_class=HTMLResponse)
def dashboard(request: Request):
    data = workbench()
    return TEMPLATES.TemplateResponse(request, "dashboard.html", {"data": data})


@app.get("/app/items", response_class=HTMLResponse)
def item_list(request: Request, q: str = "", zone: str = "", status: str = ""):
    items = repo.list_items(include_returned=True)
    query = q.strip().lower()
    if zone:
        items = [item for item in items if item["zone"] == zone]
    if status:
        items = [item for item in items if item["status"] == status]
    if query:
        items = [
            item
            for item in items
            if query
            in " ".join(
                [
                    item["id"],
                    item["slot_id"],
                    item["category"],
                    item["color"],
                    item["public_note"],
                    item["found_place"],
                ]
            ).lower()
        ]
    slots = repo.list_slots()
    zones = sorted({slot["zone"] for slot in slots})
    return TEMPLATES.TemplateResponse(
        request,
        "items.html",
        {
            "items": items,
            "zones": zones,
            "q": q,
            "zone": zone,
            "status": status,
        },
    )


@app.get("/app/items/new", response_class=HTMLResponse)
def item_new(request: Request, slot: str = ""):
    slots = repo.list_slots()
    values: dict[str, Any] = {}
    if slot and any(row["id"] == slot for row in slots):
        values["slot_id"] = slot
    return TEMPLATES.TemplateResponse(
        request,
        "item_form.html",
        {
            "item": None,
            "slots": slots,
            "values": values,
            "error": "",
        },
    )


@app.post("/app/items")
async def item_create(
    request: Request,
    slot_id: str = Form(""),
    category: str = Form(""),
    color: str = Form(""),
    public_note: str = Form(""),
    found_at: str = Form(""),
    found_place: str = Form(""),
    private_feature: str = Form(""),
    finder_name: str = Form(""),
    photo: UploadFile | None = File(None),
):
    fields = _item_fields(
        {
            "slot_id": slot_id,
            "category": category,
            "color": color,
            "public_note": public_note,
            "found_at": found_at,
            "found_place": found_place,
            "private_feature": private_feature,
            "finder_name": finder_name,
        }
    )
    try:
        content, suffix = await _photo_bytes(photo)
        item = repo.create_item(fields, actor_name())
        if content:
            path = store_photo(item["id"], content, suffix)
            repo.update_item(item["id"], {**item, "photo_path": path}, item["revision"], actor_name())
        return RedirectResponse(f"/app/items/{item['id']}", status_code=303)
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "item_form.html",
            {
                "item": None,
                "slots": repo.list_slots(),
                "values": fields,
                "error": str(exc),
            },
            status_code=400,
        )


@app.get("/app/items/{item_id}", response_class=HTMLResponse)
def item_show(request: Request, item_id: str):
    try:
        item = item_detail(item_id)
    except DomainError:
        return _not_found(request, "物品不存在")
    return TEMPLATES.TemplateResponse(
        request, "item_detail.html", {"item": item, "slots": repo.list_slots(), "error": ""}
    )


@app.get("/app/items/{item_id}/edit", response_class=HTMLResponse)
def item_edit(request: Request, item_id: str):
    try:
        item = item_detail(item_id)
    except DomainError:
        return _not_found(request, "物品不存在")
    return TEMPLATES.TemplateResponse(
        request,
        "item_form.html",
        {
            "item": item,
            "slots": repo.list_slots(),
            "values": item,
            "error": "",
        },
    )


@app.post("/app/items/{item_id}")
async def item_update(
    request: Request,
    item_id: str,
    slot_id: str = Form(""),
    category: str = Form(""),
    color: str = Form(""),
    public_note: str = Form(""),
    found_at: str = Form(""),
    found_place: str = Form(""),
    private_feature: str = Form(""),
    finder_name: str = Form(""),
    base_revision: int = Form(1),
    photo: UploadFile | None = File(None),
):
    fields = _item_fields(
        {
            "slot_id": slot_id,
            "category": category,
            "color": color,
            "public_note": public_note,
            "found_at": found_at,
            "found_place": found_place,
            "private_feature": private_feature,
            "finder_name": finder_name,
        }
    )
    try:
        content, suffix = await _photo_bytes(photo)
        current = repo.get_item(item_id)
        if current is None:
            return _not_found(request, "物品不存在")
        if content:
            fields["photo_path"] = store_photo(item_id, content, suffix)
        else:
            fields["photo_path"] = current.get("photo_path", "")
        repo.update_item(item_id, fields, base_revision, actor_name())
        return RedirectResponse(f"/app/items/{item_id}", status_code=303)
    except RevisionConflict as exc:
        return _conflict(request, str(exc), f"/app/items/{item_id}/edit")
    except DomainError as exc:
        item = repo.get_item(item_id) or {"id": item_id, "revision": base_revision}
        return TEMPLATES.TemplateResponse(
            request,
            "item_form.html",
            {
                "item": item,
                "slots": repo.list_slots(),
                "values": fields,
                "error": str(exc),
            },
            status_code=400,
        )


@app.get("/app/items/{item_id}/photo")
def item_photo(item_id: str):
    item = repo.get_item(item_id)
    if item is None or not item.get("photo_path"):
        return PlainTextResponse("没有照片", status_code=404)
    path = (repo.PHOTO_DIR.parent / item["photo_path"]).resolve()
    if repo.PHOTO_DIR.resolve() not in path.parents or not path.is_file():
        return PlainTextResponse("照片不可用", status_code=404)
    return FileResponse(path)


@app.get("/app/reports", response_class=HTMLResponse)
def report_list(request: Request):
    reports = []
    for report in repo.list_reports():
        candidates = repo.list_candidates(report["id"])
        reports.append(
            {
                **report,
                "status_label": STATUS_LABELS.get(report["status"], report["status"]),
                "candidate_count": len(candidates),
                "pending_count": len([c for c in candidates if c["status"] == "open"]),
            }
        )
    return TEMPLATES.TemplateResponse(request, "reports.html", {"reports": reports})


@app.get("/app/reports/new", response_class=HTMLResponse)
def report_new(request: Request):
    draft_id = request.query_params.get("draft", "")
    values: dict[str, Any] = {}
    proposal = None
    if draft_id:
        draft = repo.store.get_draft(draft_id)
        if draft:
            values = draft["fields"]
            proposal = draft["proposal"]
    return TEMPLATES.TemplateResponse(
        request,
        "report_form.html",
        {
            "values": values,
            "proposal": proposal,
            "error": "",
        },
    )


@app.post("/app/reports")
def report_create(
    request: Request,
    reporter_name: str = Form(""),
    reporter_contact: str = Form(""),
    category: str = Form(""),
    color: str = Form(""),
    place: str = Form(""),
    public_note: str = Form(""),
    window_start: str = Form(""),
    window_end: str = Form(""),
    private_feature: str = Form(""),
):
    fields = _report_fields(
        {
            "reporter_name": reporter_name,
            "reporter_contact": reporter_contact,
            "category": category,
            "color": color,
            "place": place,
            "public_note": public_note,
            "window_start": window_start,
            "window_end": window_end,
            "private_feature": private_feature,
        }
    )
    try:
        report = repo.create_report(fields, actor_name())
        return RedirectResponse(f"/app/reports/{report['id']}", status_code=303)
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "report_form.html",
            {
                "values": fields,
                "proposal": None,
                "error": str(exc),
            },
            status_code=400,
        )


@app.get("/app/reports/{report_id}", response_class=HTMLResponse)
def report_show(request: Request, report_id: str):
    try:
        detail = report_detail(report_id)
    except DomainError:
        return _not_found(request, "失物报告不存在")
    return TEMPLATES.TemplateResponse(request, "report_detail.html", {"detail": detail})


@app.get("/app/reports/{report_id}/matches", response_class=HTMLResponse)
def report_matches(request: Request, report_id: str):
    try:
        detail = report_detail(report_id)
    except DomainError:
        return _not_found(request, "失物报告不存在")
    report = detail["report"]
    rows = detail["candidates"]
    for row in rows:
        row["block_reason"] = handover_block_reason(row.get("item") or {}, report, row)
        row["shared_labels"] = (row.get("public_summary") or {}).get("shared", [])
        row["report_id"] = report_id
    return TEMPLATES.TemplateResponse(request, "match.html", {"report": report, "rows": rows, "detail": detail})


@app.post("/app/reports/{report_id}/refresh")
def report_refresh(report_id: str):
    try:
        count = repo.refresh_candidates(report_id, actor_name())
    except DomainError as exc:
        return RedirectResponse(f"/app/reports/{report_id}/matches?error={str(exc)}", status_code=303)
    return RedirectResponse(f"/app/reports/{report_id}/matches?added={count}", status_code=303)


@app.post("/app/candidates/{candidate_id}/verify")
def candidate_verify(
    request: Request,
    candidate_id: str,
    result: str = Form("match"),
    note: str = Form(""),
    base_revision: int = Form(1),
):
    candidate = repo.get_candidate(candidate_id)
    if candidate is None:
        return _not_found(request, "候选不存在")
    try:
        repo.verify_candidate(candidate_id, result, note, actor_name(), base_revision)
    except RevisionConflict as exc:
        return _conflict(request, str(exc), f"/app/reports/{candidate['report_id']}/matches")
    except DomainError as exc:
        return _conflict(request, str(exc), f"/app/reports/{candidate['report_id']}/matches")
    return RedirectResponse(f"/app/reports/{candidate['report_id']}/matches", status_code=303)


@app.get("/app/candidates/{candidate_id}/handover", response_class=HTMLResponse)
def handover_form(request: Request, candidate_id: str):
    candidate = repo.get_candidate(candidate_id)
    if candidate is None:
        return _not_found(request, "候选不存在")
    item, report = candidate.get("item") or {}, candidate.get("report") or {}
    reason = handover_block_reason(item, report, candidate)
    return TEMPLATES.TemplateResponse(
        request,
        "handover.html",
        {
            "candidate": candidate,
            "item": item,
            "report": report,
            "block_reason": reason,
            "error": "",
        },
    )


@app.post("/app/candidates/{candidate_id}/handover")
def handover_create(
    request: Request,
    candidate_id: str,
    handover_to: str = Form(""),
    handover_by: str = Form(""),
    note: str = Form(""),
    base_revision: int = Form(1),
):
    candidate = repo.get_candidate(candidate_id)
    if candidate is None:
        return _not_found(request, "候选不存在")
    try:
        claim = repo.handover(candidate_id, handover_to, handover_by, note, base_revision)
        return RedirectResponse(f"/app/claims/{claim['id']}", status_code=303)
    except RevisionConflict as exc:
        return _conflict(request, str(exc), f"/app/candidates/{candidate_id}/handover")
    except DomainError as exc:
        return _conflict(request, str(exc), f"/app/candidates/{candidate_id}/handover")


@app.get("/app/claims", response_class=HTMLResponse)
def claims_list(request: Request):
    claims = []
    for claim in repo.list_claims(100):
        claims.append({**claim, "item": repo.get_item(claim["item_id"]), "report": repo.get_report(claim["report_id"])})
    return TEMPLATES.TemplateResponse(request, "claims.html", {"claims": claims})


@app.get("/app/claims/{claim_id}", response_class=HTMLResponse)
def claim_show(request: Request, claim_id: str):
    try:
        claim = claim_detail(claim_id)
    except DomainError:
        return _not_found(request, "交割记录不存在")
    return TEMPLATES.TemplateResponse(request, "receipt.html", {"claim": claim})


@app.get("/app/claims/{claim_id}/receipt.md", response_class=PlainTextResponse)
def claim_markdown(claim_id: str):
    try:
        claim = claim_detail(claim_id)
    except DomainError:
        return PlainTextResponse("交割记录不存在", status_code=404)
    body = "\n".join([f"# 失物交割单 {claim['receipt_no']}", ""] + claim["lines"] + [""])
    return PlainTextResponse(
        body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{claim["receipt_no"]}.md"'},
    )


@app.get("/app/exports", response_class=HTMLResponse)
def exports_page(request: Request):
    result = build_exports(EXPORT_DIR)
    counts = result["check"]["counts"]
    return TEMPLATES.TemplateResponse(request, "exports.html", {"result": result, "counts": counts})


@app.get("/app/exports/unclaimed.csv")
def export_unclaimed():
    result = build_exports(EXPORT_DIR)
    return FileResponse(
        Path(result["out_dir"]) / "unclaimed.csv",
        media_type="text/csv; charset=utf-8",
        filename="lost-shelf-unclaimed.csv",
    )


@app.get("/app/exports/matches.csv")
def export_matches():
    result = build_exports(EXPORT_DIR)
    return FileResponse(
        Path(result["out_dir"]) / "matches.csv", media_type="text/csv; charset=utf-8", filename="lost-shelf-matches.csv"
    )


@app.get("/app/exports/handovers.csv")
def export_handovers():
    result = build_exports(EXPORT_DIR)
    return FileResponse(
        Path(result["out_dir"]) / "handovers.csv",
        media_type="text/csv; charset=utf-8",
        filename="lost-shelf-handovers.csv",
    )


@app.get("/app/exports/check.json")
def export_check():
    result = build_exports(EXPORT_DIR)
    return FileResponse(
        Path(result["out_dir"]) / "check.json", media_type="application/json", filename="lost-shelf-check.json"
    )


@app.get("/app/exports/packet.zip")
def export_packet():
    result = build_exports(EXPORT_DIR)
    return FileResponse(Path(result["packet"]), media_type="application/zip", filename="lost-shelf-pack.zip")


def _assistant_page(
    request: Request,
    *,
    ai: dict[str, Any],
    text: str = "",
    private_feature: str = "",
    contact: str = "",
    preview: dict[str, Any] | None = None,
    proposal: dict[str, Any] | None = None,
    draft_id: str = "",
    error: str = "",
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "assistant.html",
        {
            "ai": ai,
            "text": text,
            "private_feature": private_feature,
            "contact": contact,
            "preview": preview,
            "proposal": proposal,
            "draft_id": draft_id,
            "error": error,
        },
    )


@app.get("/app/assistant", response_class=HTMLResponse)
def assistant_page(request: Request):
    return _assistant_page(request, ai=settings_store.ai_view())


def _save_draft(text: str) -> dict[str, Any]:
    config = settings_store.ai_config()
    if config is None:
        raise SettingsError("尚未保存完整的 Base URL、模型名和 Key")
    client = build_model_client(config)
    draft = generate_draft(text, client, PRODUCT["fields"], config["model"])
    draft_id = repo.store.save_draft(draft["sent_text"], draft["fields"], draft, config["model"])
    draft["draft_id"] = draft_id
    return draft


def build_model_client(config: dict[str, str]) -> ModelClient:
    """独立出来便于测试替换；运行时只连用户自己配置的 OpenAI 兼容端点。"""
    return OpenAICompatibleClient(
        config["base_url"],
        config["model"],
        config["api_key"],
        ROOT / "prompts" / f"{SLUG}_extract.md",
    )


@app.post("/app/assistant/preview", response_class=HTMLResponse)
def assistant_preview(
    request: Request,
    text: str = Form(""),
    private_feature: str = Form(""),
    contact: str = Form(""),
):
    ai = settings_store.ai_view()
    preview = prepare_public_text(text, private_feature, contact)
    error = "" if preview["public_text"] else "公开描述为空；请填写可公开的类别、颜色、地点或时间。"
    return _assistant_page(
        request,
        ai=ai,
        text=text,
        private_feature=private_feature,
        contact=contact,
        preview=preview,
        error=error,
    )


@app.post("/app/assistant", response_class=HTMLResponse)
def assistant_run(
    request: Request,
    public_text: str = Form(""),
    private_feature: str = Form(""),
    contact: str = Form(""),
    confirm: str = Form(""),
):
    ai = settings_store.ai_view()
    preview = prepare_public_text(public_text, private_feature, contact)
    if confirm != "yes":
        return _assistant_page(
            request,
            ai=ai,
            text=public_text,
            private_feature=private_feature,
            contact=contact,
            preview=preview,
            error="请先核对公开内容并勾选确认，再发送给模型。",
        )
    if not preview["public_text"]:
        return _assistant_page(
            request,
            ai=ai,
            text=public_text,
            private_feature=private_feature,
            contact=contact,
            preview=preview,
            error="公开描述为空；请填写可公开的类别、颜色、地点或时间。",
        )
    try:
        draft = _save_draft(preview["public_text"])
    except SettingsError as exc:
        return _assistant_page(
            request,
            ai=ai,
            text=public_text,
            private_feature=private_feature,
            contact=contact,
            preview=preview,
            error=str(exc),
        )
    except ModelError as exc:
        return _assistant_page(
            request,
            ai=ai,
            text=public_text,
            private_feature=private_feature,
            contact=contact,
            preview=preview,
            error=exc.message,
        )
    return _assistant_page(
        request,
        ai=ai,
        text=public_text,
        private_feature=private_feature,
        contact=contact,
        preview=preview,
        proposal=draft,
        draft_id=draft["draft_id"],
    )


def _review_page(
    request: Request,
    *,
    review: dict[str, Any] | None = None,
    report: dict[str, Any] | None = None,
    detail: dict[str, Any] | None = None,
    ai: dict[str, Any] | None = None,
    error: str = "",
    memo_body: str = "",
    conflict: dict[str, Any] | None = None,
    saved: bool = False,
    status_code: int = 200,
):
    return TEMPLATES.TemplateResponse(
        request,
        "ai_review.html",
        {
            "ai": ai or settings_store.ai_view(),
            "review": review,
            "report": report,
            "detail": detail,
            "error": error,
            "memo_body": memo_body,
            "conflict": conflict,
            "saved": saved,
            "destination": review_task.destination_label(settings_store.ai_config() or {}),
        },
        status_code=status_code,
    )


def _source_token(detail: dict[str, Any]) -> str:
    report = detail.get("report") or {}
    return str(report.get("updated_at") or report.get("revision") or report.get("id") or "")


def _drive_task(state: dict[str, Any], detail: dict[str, Any], config: dict[str, str]) -> dict[str, Any]:
    state = review_task.drive(state, detail, build_model_client(config), config,
                              lambda st, expected: review_task.save_task(st, expected))
    expected = int(state["version"])
    state["version"] = expected + 1
    if state["status"] == "done" and not state.get("review_id"):
        state["result"]["review_id"] = f"review-{state['task_id']}"
        state["review_id"] = repo.store.save_review(state["result"])
    review_task.save_task(state, expected)
    return state


def _load_review(review_id: str) -> dict[str, Any]:
    record = repo.store.get_review(review_id)
    if record is None:
        raise NotFound("复核记录不存在")
    return record


@app.get("/app/reports/{report_id}/review", response_class=HTMLResponse)
def review_consent(request: Request, report_id: str):
    try:
        detail = report_detail(report_id)
    except DomainError:
        return _not_found(request, "失物报告不存在")
    return _review_page(request, report=detail["report"], detail=detail)


@app.post("/app/reports/{report_id}/review", response_class=HTMLResponse)
def review_run(request: Request, report_id: str, confirm: str = Form(""), config_fingerprint: str = Form("")):
    ai = settings_store.ai_view()
    try:
        detail = report_detail(report_id)
    except DomainError:
        return _not_found(request, "失物报告不存在")
    if confirm != "yes":
        return _review_page(
            request, report=detail["report"], detail=detail, ai=ai, error="请先核对发送范围并勾选确认，再发送给模型。"
        )
    config = settings_store.ai_config()
    if config is None or config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开确认页后再发送。", status_code=409)
    if config is None:
        return _review_page(
            request, report=detail["report"], detail=detail, ai=ai, error="尚未保存完整的 Base URL、模型名和 Key。"
        )
    token = _source_token(detail)
    state = review_task.new_task(detail["report"], config, f"review:{report_id}:{token}", token)
    state, _created = review_task.create_task(state)
    if state["status"] == "done" and state.get("review_id"):
        return RedirectResponse(f"/app/reviews/{state['review_id']}", status_code=303)
    state = _drive_task(state, detail, config)
    if state["status"] == "done" and state.get("review_id"):
        return RedirectResponse(f"/app/reviews/{state['review_id']}", status_code=303)
    return RedirectResponse(f"/app/review-tasks/{state['task_id']}", status_code=303)


@app.get("/app/review-tasks/{task_id}", response_class=HTMLResponse)
def review_task_page(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return _not_found(request, "复核任务不存在")
    detail = None
    try:
        detail = report_detail(str(state.get("run_id", "")))
    except DomainError:
        detail = None
    return TEMPLATES.TemplateResponse(request, "review_task.html", {
        "task": state, "detail": detail,
        "ai": settings_store.ai_view(), "error": "",
        "destination": state.get("destination", ""),
    })

@app.post("/app/review-tasks/{task_id}/advance")
def review_task_advance(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app", status_code=303)
    try:
        detail = report_detail(str(state.get("run_id", "")))
    except DomainError:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] in ("done", "cancelled"):
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["source_version"] != _source_token(detail):
        expected = int(state["version"])
        state["version"] = expected + 1
        state["status"] = "stale"
        state["last_error"] = "源报告在任务开始后发生变化；请重新发起复核"
        review_task.save_task(state, expected)
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if state["status"] in ("paused", "failed"):
        expected = int(state["version"])
        state["version"] = expected + 1
        state["status"] = "running"
        state["last_error"] = ""
        state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
        review_task.save_task(state, expected)
    state = _drive_task(state, detail, config)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)

@app.post("/app/review-tasks/{task_id}/cancel")
def review_task_cancel(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is not None:
        try:
            review_task.cancel_task(state, int(state["version"]))
        except review_task.TaskConflict:
            pass
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)

@app.post("/app/review-tasks/{task_id}/resume")
def review_task_resume(request: Request, task_id: str):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if review_task.config_fingerprint(config) != state["config_fingerprint"]:
        return TEMPLATES.TemplateResponse(request, "review_task.html", {
            "task": state, "detail": None,
            "ai": settings_store.ai_view(),
            "error": "模型目的地或模型名已改变；请确认新目的地后再继续。",
            "destination": state.get("destination", ""),
        }, status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["last_error"] = ""
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    review_task.save_task(state, expected)
    try:
        detail = report_detail(str(state.get("run_id", "")))
    except DomainError:
        detail = None
    if detail is not None:
        state = _drive_task(state, detail, config)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)

@app.post("/app/review-tasks/{task_id}/reconfirm")
def review_task_reconfirm(request: Request, task_id: str, config_fingerprint: str = Form("")):
    state = review_task.get_task(task_id)
    if state is None:
        return RedirectResponse("/app", status_code=303)
    config = settings_store.ai_config()
    if config is None:
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    state["config_fingerprint"] = review_task.config_fingerprint(config)
    state["destination"] = review_task.destination_label(config)
    state["model_label"] = config["model"]
    if state["status"] != "config_changed":
        return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)
    if config_fingerprint != review_task.config_fingerprint(config):
        return PlainTextResponse("确认页已过期；请重新打开任务页后再确认。", status_code=409)
    expected = int(state["version"])
    state["version"] = expected + 1
    state["status"] = "running"
    state["last_error"] = ""
    state["deadline_at"] = (datetime.now(timezone.utc) + review_task.TASK_TTL).isoformat()
    review_task.save_task(state, expected)
    return RedirectResponse(f"/app/review-tasks/{task_id}", status_code=303)


@app.get("/app/reviews/{review_id}.md")
def review_export_md(request: Request, review_id: str):
    try:
        record = _load_review(review_id)
    except NotFound:
        return _not_found(request, "复核记录不存在")
    return PlainTextResponse(review_markdown(record), media_type="text/markdown; charset=utf-8")


@app.get("/app/reviews/{review_id}", response_class=HTMLResponse)
def review_result(request: Request, review_id: str, saved: int = 0):
    try:
        record = _load_review(review_id)
    except NotFound:
        return _not_found(request, "复核记录不存在")
    return _review_page(request, review=record, saved=bool(saved))


@app.post("/app/reviews/{review_id}/memo", response_class=HTMLResponse)
def review_save_memo(
    request: Request,
    review_id: str,
    memo_body: str = Form(""),
    revision: int = Form(0),
):
    try:
        record = _load_review(review_id)
    except NotFound:
        return _not_found(request, "复核记录不存在")
    body = memo_body.strip()
    if not body:
        return _review_page(request, review=record, error="备忘录正文为空，未保存。", memo_body=body)
    try:
        repo.store.update_review(review_id, revision, body, datetime.now(timezone.utc).isoformat())
    except RevisionConflict as exc:
        current = getattr(exc, "current", revision)
        fresh = repo.store.get_review(review_id)
        return _review_page(
            request,
            review=fresh,
            error="复核备忘录已被其他会话保存，请核对后以当前版本为准。",
            memo_body=body,
            conflict={"current": current, "submitted": revision},
            status_code=409,
        )
    fresh = repo.store.get_review(review_id)
    return _review_page(request, review=fresh, saved=True)


@app.get("/app/me", response_class=HTMLResponse)
def me(request: Request):
    return TEMPLATES.TemplateResponse(request, "me.html", {"settings": load_settings()})


@app.get("/app/settings")
def settings_page(request: Request, saved: int = 0):
    return TEMPLATES.TemplateResponse(
        request,
        "settings.html",
        {
            "settings": load_settings(),
            "ai": settings_store.ai_view(),
            "saved": saved,
        },
    )


@app.post("/app/settings")
def save_profile(display_name: str = Form("本机用户"), unit: str = Form("件")):
    settings_store.save_profile(display_name, unit)
    return RedirectResponse("/app/settings?saved=1", status_code=303)


@app.get("/app/settings/ai")
def ai_settings_page(request: Request, saved: int = 0):
    return TEMPLATES.TemplateResponse(
        request,
        "settings_ai.html",
        {
            "ai": settings_store.ai_view(),
            "error": "",
            "saved": bool(saved),
        },
    )


@app.post("/app/settings/ai")
def save_ai(base_url: str = Form(""), model: str = Form(""), api_key: str = Form("")):
    settings_store.save_ai(base_url, model, api_key)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/test")
def test_ai(request: Request):
    config = settings_store.ai_config()
    if config is None:
        return TEMPLATES.TemplateResponse(
            request,
            "settings_ai.html",
            {
                "ai": settings_store.ai_view(),
                "error": "先保存 Base URL、模型名和 Key，再测试",
                "saved": False,
            },
        )
    try:
        client = build_model_client(config)
        client.test_connection()
    except (ModelError, SettingsError) as exc:
        message = exc.message if isinstance(exc, ModelError) else str(exc)
        settings_store.mark_test(False, message)
        return TEMPLATES.TemplateResponse(
            request,
            "settings_ai.html",
            {
                "ai": settings_store.ai_view(),
                "error": message,
                "saved": False,
            },
        )
    settings_store.mark_test(True)
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.post("/app/settings/ai/delete-key")
def delete_ai_key():
    settings_store.delete_key()
    return RedirectResponse("/app/settings/ai?saved=1", status_code=303)


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    return TEMPLATES.TemplateResponse(request, "help.html", {})


@app.get("/health")
def health():
    return doctor()


@app.get("/legacy", response_class=HTMLResponse)
def legacy_page(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "legacy.html",
        {
            "values": {},
            "records": repo.store.list("lost-shelf", 10),
            "error": "",
        },
    )


@app.get("/app/run")
def legacy_entry():
    return RedirectResponse("/legacy", status_code=307)


@app.post("/app/run")
async def legacy_run(request: Request):
    form = await request.form()
    fields = {name: str(form.get(name, "")) for name in ("found", "claims")}
    try:
        data = execute(fields)
        repo.store.save("lost-shelf", data["status"], data["fields"], data["result"], data["id"])
    except DomainError as exc:
        return TEMPLATES.TemplateResponse(
            request,
            "legacy.html",
            {
                "values": fields,
                "records": repo.store.list("lost-shelf", 10),
                "error": str(exc),
            },
            status_code=400,
        )
    return RedirectResponse(f"/legacy/records/{data['id']}", status_code=303)


@app.get("/legacy/records/{record_id}.csv", response_class=PlainTextResponse)
def legacy_csv(record_id: str):
    rec = repo.store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    content = rec["result"].get("artifact", {}).get("content", "")
    if not content:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=["label", "value"])
        writer.writeheader()
        writer.writerows([{"label": m["label"], "value": m["value"]} for m in rec["result"].get("metrics", [])])
        content = out.getvalue()
    return PlainTextResponse(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{record_id}.csv"'},
    )


@app.get("/legacy/records/{record_id}.md", response_class=PlainTextResponse)
def legacy_md(record_id: str):
    rec = repo.store.get(record_id)
    if rec is None:
        return PlainTextResponse("记录不存在", status_code=404)
    return PlainTextResponse(
        _markdown(rec),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{record_id}.md"'},
    )


@app.get("/legacy/records/{record_id}", response_class=HTMLResponse)
def legacy_record(request: Request, record_id: str):
    rec = repo.store.get(record_id)
    if rec is None:
        return _not_found(request, "旧记录不存在")
    return TEMPLATES.TemplateResponse(request, "legacy_record.html", {"rec": rec})


def _markdown(rec: dict[str, Any]) -> str:
    lines = [f"# {rec['result']['title']}", "", rec["result"]["summary"], ""]
    for metric in rec["result"].get("metrics", []):
        lines.append(f"- **{metric['label']}**：{metric['value']}")
    for section in rec["result"].get("sections", []):
        lines += ["", f"## {section['heading']}"]
        if section.get("type") == "table":
            lines.append("| " + " | ".join(section["columns"]) + " |")
            lines.append("| " + " | ".join("---" for _ in section["columns"]) + " |")
            for row in section["rows"]:
                lines.append("| " + " | ".join(str(v) for v in row) + " |")
        elif section.get("type") == "list":
            lines += [f"- {item}" for item in section.get("items", [])]
        else:
            lines.append(section.get("text", ""))
    return "\n".join(lines) + "\n"


def store_photo(item_id: str, content: bytes, suffix: str) -> str:
    repo.PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    target = repo.PHOTO_DIR / f"{item_id}{suffix}"
    target.write_bytes(content)
    return f"photos/{target.name}"


@app.exception_handler(NotFound)
async def not_found_handler(request: Request, exc: NotFound):
    return _not_found(request, str(exc))


@app.exception_handler(RevisionConflict)
async def conflict_handler(request: Request, exc: RevisionConflict):
    return _conflict(request, str(exc))


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError):
    return _render_error(request, str(exc), 400)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return _not_found(request, "页面不存在")
    return _render_error(request, str(exc.detail), exc.status_code)
