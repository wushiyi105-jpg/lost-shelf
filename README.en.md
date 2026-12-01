# Lost Shelf

**A local lost-and-found locker desk. The public shelf shows only safe fields; private verification cues stay with staff, and every handover leaves a receipt that can be looked up later.**

Lost Shelf is built for the moment when two items look identical and only the owner knows the one private detail. Public descriptions can narrow the candidates, but they must never be enough to hand an item over.

## What is in this build

The seeded desk has 12 locker slots, 8 found items, 6 loss reports, 8 public-match candidates and 1 historical handover:

- `F-001` and `F-002` are both black folding umbrellas at the A-zone front desk, with the same public description. `F-001` has no sticker on the handle; `F-002` has an orange cat sticker.
- `L-001` (林岚) reports a black umbrella lost at the front desk on 2026-11-28 between 17:00 and 18:00. `M-001` is rejected because `F-001` has no sticker; `M-002` is verified against `F-002`, which is reserved for `L-001`.
- `F-006` was handed over against `L-003`; receipt `LS-2026-001` stays available for follow-up.
- Current counts: **7 active items (6 stored, 1 reserved), 4 open reports, 1 ready report, 1 closed report, 5 pending candidates, 1 historical handover**.

These numbers come from SQLite, not from a screenshot. Pages, `python -m lost_shelf summary` and `examples/check.json` read the same database.

## Run

```powershell
uv sync --locked
uv run python -m lost_shelf seed
uv run python -m lost_shelf web --port 8000
```

Open `http://127.0.0.1:8000`.

- Database: `data/lost-shelf.db`; override with `LOST_SHELF_DB`.
- Photos: `data/photos`; override with `LOST_SHELF_PHOTOS`.
- Settings: `data/settings.json`; the model key is encrypted separately.

Other commands:

```powershell
uv run python -m lost_shelf summary
uv run python -m lost_shelf doctor
uv run python -m lost_shelf export --out-dir examples
uv run python -m lost_shelf demo
```

## Main flow

1. **Locker desk** `/app`: 12 numbered lockers, including empty ones; items and open reports side by side.
2. **Register a found item** `/app/items/new`: locker, public note, private cue, found time/place and an optional photo. The private cue is only shown on staff pages.
3. **Register a loss report** `/app/reports/new`: public fields plus the owner-only private cue. Saving creates public candidates from matching category and colour.
4. **Match desk** `/app/reports/{id}/matches`: staff compare both private cues. A match reserves the item and moves the report to `ready`; a mismatch rejects the candidate.
5. **Handover** `/app/candidates/{id}/handover`: possible only after private verification, when the item is not reserved by another report and the report is still open. It creates an `LS-2026-xxx` receipt, marks the item returned, closes the report and closes other candidates.
6. **Follow-up and export** `/app/claims`, `/app/exports`: revisit every receipt, download CSV/Markdown, `check.json`, `SHA256SUMS.txt` and a deterministic ZIP.

## Real exports

`examples/` is generated from the current database:

```text
examples/
  unclaimed.csv            7 active items, public fields only
  matches.csv              candidate verification results for staff
  handovers.csv            historical handovers
  receipts/CL-2026-001.md  receipt LS-2026-001
  check.json               counts and source hashes
  SHA256SUMS.txt
  lost-shelf-pack.zip      deterministic archive
```

`unclaimed.csv` does not contain `private_feature`, reporter contact details or verification notes. `matches.csv` is a staff export: it keeps the verification result and staff name, but not private cue text or free-text notes (notes stay in the staff UI).

## Public / private boundary

- `/shelf` uses `item_public_view()` only: item id, locker, zone, category, colour, public note, found time/place and status.
- `/app`, item detail and match pages are staff pages and do show private cues. This is a local single-user build; add authentication and authorisation before exposing it to multiple users.
- AI extraction is limited to `category`, `color`, `place`, `window_start`, `window_end`, `public_note`. The assistant first shows the exact public text that will be sent and waits for an explicit confirmation. Private cues, contact details, ID numbers and bank card numbers are not sent. Every suggested field is marked “pending review”.
- If no key is configured, authentication fails, rate limiting occurs, the request times out or the JSON is invalid, the original text is kept and the failure is shown. There is no local-rule fallback pretending to be AI.

## AI settings

`/app/settings/ai` accepts an OpenAI-compatible `/chat/completions` endpoint. Saving does not call the model. The key is encrypted with Fernet on this machine and only the last four characters are displayed. The assistant previews the exact public payload and requires confirmation before sending. “Test connection” makes one minimal request and records the result. CI never calls a third-party model; real model verification needs your own key.

## Engineering

FastAPI + Jinja + SQLite + SQLAlchemy + Alembic + Pydantic + Typer, Python ≥3.10.

```text
lost_shelf/domain/     public matching, private verification, handover gates, receipt text
lost_shelf/app/        workbench, detail, exports, AI drafts
lost_shelf/ports/      ModelClient / Store protocols
lost_shelf/adapters/   SQLAlchemy models, OpenAI-compatible client
lost_shelf/iface/      FastAPI routes, product config, encrypted settings
```

Local checks:

```powershell
uv run ruff check .
uv run mypy lost_shelf
uv run pytest --cov=lost_shelf --cov-report=term-missing
uv run alembic upgrade head
```

CI runs on Python 3.10 and 3.12: locked sync, Ruff, pytest + coverage (≥70%), empty-database migration, real export checks, Docker health; tags build a GHCR image and publish Release assets.

## Known limits

- Local single-user build: no login, roles or signed audit trail. Add an identity layer before multi-user deployment.
- Photos accept JPEG/PNG/WebP up to 3 MB; no EXIF stripping, malware scan or OCR.
- `/shelf` is a separate public view, but staff pages in the same process are not authenticated. This is not a public multi-tenant deployment.
- Real-user testing, real model calls, weak networks and mobile keyboard behaviour still need field validation.
- A receipt is a local record, not a legal e-signature or third-party timestamp.

## UI evidence

Screenshots are real Playwright/Chromium captures from this build, not mockups. See `assets/shots/`, `assets/shots-metrics.json` and `assets/demo.gif`.

## Author

小米 · GitHub [@wushiyi105-jpg](https://github.com/wushiyi105-jpg) · 17612850106

## License

MIT.
