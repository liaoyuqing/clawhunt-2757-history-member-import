"""CRM-lite tables used by the import pipeline.

Business tables follow the platform convention: UUID primary key plus org_id,
site_id, created_at, created_by, updated_at and deleted_at (soft delete).
Money is not part of this work order, so no currency columns exist here.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ImportUpload(Base):
    __tablename__ = "import_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    layout: Mapped[str] = mapped_column(String(16), default="two_sheet", nullable=False)
    sheets_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)


class ImportJob(Base, AuditMixin):
    __tablename__ = "import_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    upload_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    mapping_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    options_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    company_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    contact_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    companies_imported: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    contacts_imported: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    contacts_missing_phone: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    contacts_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Company(Base, AuditMixin):
    __tablename__ = "companies"
    __table_args__ = (
        Index("ix_companies_org_credit", "org_id", "credit_code"),
        Index("ix_companies_job", "import_job_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    import_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    credit_code: Mapped[str] = mapped_column(String(18), nullable=False)
    industry_direction: Mapped[str | None] = mapped_column(String(120), nullable=True)
    membership_tier: Mapped[str | None] = mapped_column(String(60), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    member_since: Mapped[str | None] = mapped_column(String(10), nullable=True)

    contacts: Mapped[list["Contact"]] = relationship(back_populates="company")


class Contact(Base, AuditMixin):
    __tablename__ = "contacts"
    __table_args__ = (Index("ix_contacts_job", "import_job_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    company_id: Mapped[str] = mapped_column(String(36), ForeignKey("companies.id"), nullable=False)
    import_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    is_primary: Mapped[bool] = mapped_column(default=False, nullable=False)

    company: Mapped[Company] = relationship(back_populates="contacts")


class ImportJobError(Base):
    __tablename__ = "import_job_errors"
    __table_args__ = (Index("ix_import_job_errors_job", "job_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("import_jobs.id"), nullable=False)
    sheet: Mapped[str] = mapped_column(String(64), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    credit_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
