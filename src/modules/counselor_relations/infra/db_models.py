from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from .. import domain


class StudentRelationModel(BaseModel):
    __tablename__ = "counselor_relation_students"
    __table_args__ = (
        sa.CheckConstraint(
            "(assigned_counselor_id IS NULL AND assigned_at IS NULL) OR "
            "(assigned_counselor_id IS NOT NULL AND assigned_at IS NOT NULL)",
            name="ck_counselor_relation_students_assignment_complete",
        ),
        sa.Index(
            "ix_counselor_relation_students_counselor",
            "assigned_counselor_id",
            sa.text("assigned_at DESC"),
            sa.text("student_id DESC"),
            postgresql_where=sa.text("assigned_counselor_id IS NOT NULL"),
        ),
    )

    student_id: so.Mapped[domain.StudentId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    assigned_counselor_id: so.Mapped[domain.CounselorId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    assigned_at: so.Mapped[datetime | None]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class StudentProfileProjectionModel(BaseModel):
    __tablename__ = "counselor_relation_student_profiles"
    __table_args__ = (
        sa.Index(
            "ix_counselor_relation_student_profiles_name_trgm",
            "normalized_full_name",
            postgresql_using="gin",
            postgresql_ops={"normalized_full_name": "gin_trgm_ops"},
        ),
        sa.Index(
            "ix_counselor_relation_student_profiles_curriculum_id",
            "curriculum_id",
        ),
    )

    student_id: so.Mapped[domain.StudentId] = so.mapped_column(
        sa.ForeignKey(
            f"{StudentRelationModel.__tablename__}.student_id", ondelete="CASCADE"
        ),
        primary_key=True,
    )
    full_name: so.Mapped[str] = so.mapped_column(sa.String(511))
    normalized_full_name: so.Mapped[str] = so.mapped_column(sa.String(511))
    curriculum_id: so.Mapped[domain.CurriculumId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    identity_updated_at: so.Mapped[datetime]
    identity_event_id: so.Mapped[UUID | None] = so.mapped_column(sa.Uuid(as_uuid=True))
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class CounselorInvitationModel(BaseModel):
    __tablename__ = "counselor_relation_invitations"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'PENDING' AND decided_at IS NULL) OR "
            "(status <> 'PENDING' AND decided_at IS NOT NULL)",
            name="ck_counselor_relation_invitations_lifecycle",
        ),
        sa.Index(
            "uq_counselor_relation_pending_pair",
            "counselor_id",
            "student_id",
            unique=True,
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
        sa.Index(
            "uq_counselor_relation_accepted_student",
            "student_id",
            unique=True,
            postgresql_where=sa.text("status = 'ACCEPTED'"),
        ),
        sa.Index(
            "ix_counselor_relation_sent_pending",
            "counselor_id",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
        sa.Index(
            "ix_counselor_relation_received_pending",
            "student_id",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
        sa.Index(
            "ix_counselor_relation_student_invitation_history",
            "student_id",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
        ),
        sa.Index(
            "ix_counselor_relation_counselor_status_page",
            "counselor_id",
            "status",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
        ),
    )

    id: so.Mapped[domain.InvitationId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    counselor_id: so.Mapped[domain.CounselorId] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    student_id: so.Mapped[domain.StudentId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(
            f"{StudentRelationModel.__tablename__}.student_id", ondelete="CASCADE"
        ),
    )
    status: so.Mapped[domain.InvitationStatus] = so.mapped_column(
        sa.Enum(domain.InvitationStatus)
    )
    created_at: so.Mapped[datetime]
    decided_at: so.Mapped[datetime | None]
