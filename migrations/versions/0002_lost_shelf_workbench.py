"""lost shelf workbench

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shelf_slots",
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("zone", sa.String(24), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_shelf_slots_zone", "shelf_slots", ["zone"])

    op.create_table(
        "found_items",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("slot_id", sa.String(12), sa.ForeignKey("shelf_slots.id"), nullable=False),
        sa.Column("zone", sa.String(24), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("color", sa.String(40), nullable=False),
        sa.Column("public_note", sa.String(240), nullable=False, server_default=""),
        sa.Column("found_at", sa.String(40), nullable=False),
        sa.Column("found_place", sa.String(80), nullable=False),
        sa.Column("private_feature", sa.Text(), nullable=False),
        sa.Column("finder_name", sa.String(80), nullable=False, server_default=""),
        sa.Column("photo_path", sa.String(240), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="stored"),
        sa.Column("reserved_for", sa.String(24), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_found_items_slot_id", "found_items", ["slot_id"])
    op.create_index("ix_found_items_zone", "found_items", ["zone"])
    op.create_index("ix_found_items_category", "found_items", ["category"])
    op.create_index("ix_found_items_color", "found_items", ["color"])
    op.create_index("ix_found_items_found_at", "found_items", ["found_at"])
    op.create_index("ix_found_items_status", "found_items", ["status"])

    op.create_table(
        "loss_reports",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("reporter_name", sa.String(80), nullable=False),
        sa.Column("reporter_contact", sa.String(120), nullable=False, server_default=""),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("color", sa.String(40), nullable=False),
        sa.Column("place", sa.String(80), nullable=False),
        sa.Column("public_note", sa.String(240), nullable=False, server_default=""),
        sa.Column("window_start", sa.String(40), nullable=False, server_default=""),
        sa.Column("window_end", sa.String(40), nullable=False, server_default=""),
        sa.Column("private_feature", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_loss_reports_category", "loss_reports", ["category"])
    op.create_index("ix_loss_reports_color", "loss_reports", ["color"])
    op.create_index("ix_loss_reports_status", "loss_reports", ["status"])

    op.create_table(
        "match_candidates",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("report_id", sa.String(24), sa.ForeignKey("loss_reports.id"), nullable=False),
        sa.Column("item_id", sa.String(24), sa.ForeignKey("found_items.id"), nullable=False),
        sa.Column("public_summary", sa.JSON(), nullable=False),
        sa.Column("private_result", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("verified_by", sa.String(80), nullable=False, server_default=""),
        sa.Column("verified_at", sa.String(40), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("report_id", "item_id", name="uq_match_report_item"),
    )
    op.create_index("ix_match_candidates_report_id", "match_candidates", ["report_id"])
    op.create_index("ix_match_candidates_item_id", "match_candidates", ["item_id"])
    op.create_index("ix_match_candidates_status", "match_candidates", ["status"])

    op.create_table(
        "claim_events",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("receipt_no", sa.String(32), nullable=False, unique=True),
        sa.Column("candidate_id", sa.String(24), sa.ForeignKey("match_candidates.id"), nullable=False, unique=True),
        sa.Column("item_id", sa.String(24), sa.ForeignKey("found_items.id"), nullable=False),
        sa.Column("report_id", sa.String(24), sa.ForeignKey("loss_reports.id"), nullable=False),
        sa.Column("handover_to", sa.String(80), nullable=False),
        sa.Column("handover_by", sa.String(80), nullable=False),
        sa.Column("handover_at", sa.String(40), nullable=False),
        sa.Column("verification_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_claim_events_receipt_no", "claim_events", ["receipt_no"])
    op.create_index("ix_claim_events_item_id", "claim_events", ["item_id"])
    op.create_index("ix_claim_events_report_id", "claim_events", ["report_id"])

    op.create_table(
        "activity_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("object_type", sa.String(24), nullable=False),
        sa.Column("object_id", sa.String(24), nullable=False),
        sa.Column("event", sa.String(48), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(80), nullable=False, server_default="本机用户"),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_activity_log_object_type", "activity_log", ["object_type"])
    op.create_index("ix_activity_log_object_id", "activity_log", ["object_id"])

    op.create_table(
        "assistant_drafts",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("proposal", sa.JSON(), nullable=False),
        sa.Column("model_label", sa.String(80), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.String(40), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("assistant_drafts")
    op.drop_table("activity_log")
    op.drop_table("claim_events")
    op.drop_table("match_candidates")
    op.drop_table("loss_reports")
    op.drop_table("found_items")
    op.drop_table("shelf_slots")
