"""split identity accounts and add referral achievements

Revision ID: f8a9c1d2e3b4
Revises: e5c7a2b4d810
Create Date: 2026-08-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision: str = "f8a9c1d2e3b4"
down_revision: str | Sequence[str] | None = "e5c7a2b4d810"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE platformrole ADD VALUE IF NOT EXISTS 'COUNSELOR'")
        op.execute("ALTER TYPE achievementcode ADD VALUE IF NOT EXISTS 'REFERRALS'")

    op.rename_table("users", "identity_accounts")
    op.drop_index("ix_users_status", table_name="identity_accounts")
    op.create_index(
        "ix_identity_accounts_status", "identity_accounts", ["status"]
    )
    op.execute(
        "ALTER TABLE identity_accounts RENAME CONSTRAINT "
        "users_phone_number_key TO uq_identity_accounts_phone_number"
    )

    op.create_table(
        "identity_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_name", sa.String(255), nullable=False),
        sa.Column("first_name", sa.String(255), nullable=False),
        sa.Column("invitation_code", sa.String(12), nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["identity_accounts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"], ["identity_accounts.id"]
        ),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint(
            "invitation_code", name="uq_identity_profiles_invitation_code"
        ),
    )
    op.create_index(
        "ix_identity_profiles_invited_by_user_id",
        "identity_profiles",
        ["invited_by_user_id"],
    )

    op.execute(
        "INSERT INTO identity_profiles "
        "(user_id, first_name, last_name, invitation_code, invited_by_user_id) "
        "SELECT id, first_name, last_name, upper(substr(md5(id::text), 1, 12)), "
        "NULL FROM identity_accounts"
    )
    op.drop_column("identity_accounts", "first_name")
    op.drop_column("identity_accounts", "last_name")

    op.add_column(
        "gamification_profiles",
        sa.Column(
            "activated_invite_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_gamification_invite_count_nonnegative",
        "gamification_profiles",
        "activated_invite_count >= 0",
    )
    op.alter_column(
        "gamification_profiles", "activated_invite_count", server_default=None
    )

    achievement_code = postgresql.ENUM(
        "CONSISTENCY", "REFERRALS", name="achievementcode", create_type=False
    )
    op.create_table(
        "gamification_achievement_definitions",
        sa.Column("achievement_code", achievement_code, nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("required_progress", sa.Integer(), nullable=False),
        sa.Column("reward_xp", sa.Integer(), nullable=False),
        sa.Column("reward_frozen_days", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "level > 0", name="ck_achievement_definition_level"
        ),
        sa.CheckConstraint(
            "required_progress > 0", name="ck_achievement_definition_progress"
        ),
        sa.CheckConstraint(
            "reward_xp >= 0 AND reward_frozen_days >= 0",
            name="ck_achievement_definition_rewards",
        ),
        sa.PrimaryKeyConstraint("achievement_code", "level"),
    )
    definitions = sa.table(
        "gamification_achievement_definitions",
        sa.column("achievement_code", achievement_code),
        sa.column("level", sa.Integer()),
        sa.column("required_progress", sa.Integer()),
        sa.column("reward_xp", sa.Integer()),
        sa.column("reward_frozen_days", sa.Integer()),
        sa.column("enabled", sa.Boolean()),
    )
    op.bulk_insert(
        definitions,
        [
            {"achievement_code": "CONSISTENCY", "level": 1, "required_progress": 7, "reward_xp": 100, "reward_frozen_days": 0, "enabled": True},
            {"achievement_code": "CONSISTENCY", "level": 2, "required_progress": 30, "reward_xp": 200, "reward_frozen_days": 0, "enabled": True},
            {"achievement_code": "CONSISTENCY", "level": 3, "required_progress": 100, "reward_xp": 300, "reward_frozen_days": 1, "enabled": True},
            {"achievement_code": "REFERRALS", "level": 1, "required_progress": 1, "reward_xp": 50, "reward_frozen_days": 0, "enabled": True},
            {"achievement_code": "REFERRALS", "level": 2, "required_progress": 5, "reward_xp": 150, "reward_frozen_days": 0, "enabled": True},
            {"achievement_code": "REFERRALS", "level": 3, "required_progress": 10, "reward_xp": 300, "reward_frozen_days": 0, "enabled": True},
        ],
    )
    op.create_foreign_key(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        "gamification_achievement_definitions",
        ["achievement_code", "achievement_level"],
        ["achievement_code", "level"],
    )
    op.create_table(
        "gamification_activated_referrals",
        sa.Column("invitee_user_id", sa.Uuid(), nullable=False),
        sa.Column("inviter_user_id", sa.Uuid(), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("invitee_user_id"),
        sa.UniqueConstraint("source_event_id"),
    )
    op.create_index(
        "ix_gamification_activated_referrals_inviter_user_id",
        "gamification_activated_referrals",
        ["inviter_user_id"],
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        connection = op.get_bind()
        counselor_count = connection.scalar(
            sa.text(
                "SELECT count(*) FROM identity_accounts WHERE role = 'COUNSELOR'"
            )
        )
        referral_count = connection.scalar(
            sa.text("SELECT count(*) FROM gamification_activated_referrals")
        )
        referral_achievement_count = connection.scalar(
            sa.text(
                "SELECT count(*) FROM gamification_achievements "
                "WHERE achievement_code = 'REFERRALS'"
            )
        )
        invited_count = connection.scalar(
            sa.text(
                "SELECT count(*) FROM identity_profiles "
                "WHERE invited_by_user_id IS NOT NULL"
            )
        )
        if (
            counselor_count
            or referral_count
            or referral_achievement_count
            or invited_count
        ):
            raise RuntimeError(
                "downgrade would discard counselor or invitation data"
            )

    op.drop_index(
        "ix_gamification_activated_referrals_inviter_user_id",
        table_name="gamification_activated_referrals",
    )
    op.drop_table("gamification_activated_referrals")
    op.drop_constraint(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        type_="foreignkey",
    )
    op.drop_table("gamification_achievement_definitions")
    op.drop_constraint(
        "ck_gamification_invite_count_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_column("gamification_profiles", "activated_invite_count")

    op.add_column(
        "identity_accounts", sa.Column("first_name", sa.String(255), nullable=True)
    )
    op.add_column(
        "identity_accounts", sa.Column("last_name", sa.String(255), nullable=True)
    )
    op.execute(
        "UPDATE identity_accounts AS account SET "
        "first_name = profile.first_name, last_name = profile.last_name "
        "FROM identity_profiles AS profile WHERE profile.user_id = account.id"
    )
    op.alter_column("identity_accounts", "first_name", nullable=False)
    op.alter_column("identity_accounts", "last_name", nullable=False)
    op.drop_index(
        "ix_identity_profiles_invited_by_user_id", table_name="identity_profiles"
    )
    op.drop_table("identity_profiles")
    op.execute(
        "ALTER TABLE identity_accounts RENAME CONSTRAINT "
        "uq_identity_accounts_phone_number TO users_phone_number_key"
    )
    op.drop_index("ix_identity_accounts_status", table_name="identity_accounts")
    op.rename_table("identity_accounts", "users")
    op.create_index("ix_users_status", "users", ["status"])

    op.execute("ALTER TYPE achievementcode RENAME TO achievementcode_old")
    op.execute("CREATE TYPE achievementcode AS ENUM ('CONSISTENCY')")
    op.execute(
        "ALTER TABLE gamification_achievements ALTER COLUMN achievement_code "
        "TYPE achievementcode USING achievement_code::text::achievementcode"
    )
    op.execute("DROP TYPE achievementcode_old")
    op.execute("ALTER TYPE platformrole RENAME TO platformrole_old")
    op.execute("CREATE TYPE platformrole AS ENUM ('ADMIN', 'USER')")
    op.execute(
        "ALTER TABLE users ALTER COLUMN role TYPE platformrole "
        "USING role::text::platformrole"
    )
    op.execute("DROP TYPE platformrole_old")
