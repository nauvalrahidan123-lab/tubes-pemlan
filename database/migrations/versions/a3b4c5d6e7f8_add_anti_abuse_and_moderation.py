"""add anti-abuse, email verification, post auto-hide, and chat room mutes

Revision ID: a3b4c5d6e7f8
Revises: f1a2b3c4d5e6
Create Date: 2026-12-26 19:55:00
"""

from alembic import op
import sqlalchemy as sa

revision = "a3b4c5d6e7f8"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("email_verified", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(
            sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("email_verification_code_hash", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(
            sa.Column("email_verification_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column("late_cancel_count", sa.Integer(), server_default="0", nullable=False)
        )
        batch_op.add_column(
            sa.Column("tournament_register_blocked_until", sa.DateTime(timezone=True), nullable=True)
        )

    # Tandai akun existing/seed sebagai terverifikasi agar tidak terkunci; akun baru mulai False.
    op.execute("UPDATE users SET email_verified = TRUE, email_verified_at = CURRENT_TIMESTAMP")

    with op.batch_alter_table("posts") as batch_op:
        batch_op.add_column(
            sa.Column("is_hidden", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(
            sa.Column("hidden_reason", sa.String(length=255), nullable=True)
        )

    op.create_table(
        "chat_room_mutes",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("room_id", sa.Integer(), sa.ForeignKey("chat_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("muted_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("muted_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("room_id", "user_id", name="uq_chat_room_mutes_room_user"),
    )
    op.create_index("idx_chat_room_mutes_room_user", "chat_room_mutes", ["room_id", "user_id"])


def downgrade() -> None:
    op.drop_index("idx_chat_room_mutes_room_user", table_name="chat_room_mutes")
    op.drop_table("chat_room_mutes")
    with op.batch_alter_table("posts") as batch_op:
        batch_op.drop_column("hidden_reason")
        batch_op.drop_column("is_hidden")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("tournament_register_blocked_until")
        batch_op.drop_column("late_cancel_count")
        batch_op.drop_column("email_verification_expires_at")
        batch_op.drop_column("email_verification_code_hash")
        batch_op.drop_column("email_verified_at")
        batch_op.drop_column("email_verified")
