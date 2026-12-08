"""S2-CRM seam.

The import pipeline never writes CRM tables directly; it calls this gateway.
``LocalCrmGateway`` persists into the fixture's CRM-lite tables so the E2E
suite exercises a real database, while an integrated deployment swaps in
``S2CrmHttpGateway`` (sketched at the bottom) without touching the importer.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from ..models import Company, Contact, ImportJob
from ..services.planning import CompanyRecord, ContactRecord


@dataclass(frozen=True)
class CompanyUpsert:
    name: str
    credit_code: str
    industry_direction: str | None
    membership_tier: str | None
    city: str | None
    member_since: str | None
    source_row: int


@dataclass(frozen=True)
class ContactUpsert:
    company_id: str
    name: str
    phone: str | None
    email: str | None
    is_primary: bool
    source_row: int


class CrmGateway(Protocol):
    def upsert_company(self, job: ImportJob, record: CompanyRecord) -> str:
        ...

    def upsert_contact(self, job: ImportJob, record: ContactRecord, company_id: str) -> str:
        ...


class LocalCrmGateway:
    """Writes the fixture's own CRM-lite tables inside the current session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_company(self, job: ImportJob, record: CompanyRecord) -> str:
        company = Company(
            org_id=job.org_id,
            site_id=job.site_id,
            import_job_id=job.id,
            source_row=record.row,
            name=record.name,
            credit_code=record.credit_code,
            industry_direction=record.industry_direction,
            membership_tier=record.membership_tier,
            city=record.city,
            member_since=record.member_since,
            created_by="import-job",
        )
        self._session.add(company)
        self._session.flush()
        return company.id

    def upsert_contact(self, job: ImportJob, record: ContactRecord, company_id: str) -> str:
        contact = Contact(
            org_id=job.org_id,
            site_id=job.site_id,
            company_id=company_id,
            import_job_id=job.id,
            source_row=record.row,
            name=record.name,
            phone=record.phone,
            email=record.email,
            is_primary=record.is_primary,
            created_by="import-job",
        )
        self._session.add(contact)
        self._session.flush()
        return contact.id


class S2CrmHttpGateway:  # pragma: no cover - integration sketch, not used by tests
    """Production adapter; wire it in ``create_app`` when S2-CRM is reachable."""

    def __init__(self, base_url: str, token: str, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def upsert_company(self, job: ImportJob, record: CompanyRecord) -> str:
        raise NotImplementedError(
            "POST {base}/internal/crm/companies with CompanyUpsert; returns company_id"
        )

    def upsert_contact(self, job: ImportJob, record: ContactRecord, company_id: str) -> str:
        raise NotImplementedError(
            "POST {base}/internal/crm/contacts with ContactUpsert; returns contact_id"
        )
