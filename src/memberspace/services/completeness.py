"""System-side completeness report (SQL aggregates over imported rows).

The numbers produced here must match ``scripts/completeness_check.py``, which
recomputes the same ratios from the source workbook with its own parsing and
validation code. Keeping the two implementations separate is the point of the
AC: a shared helper would make a zero difference meaningless.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Company, Contact

RATIO_PLACES = 6

KEY_FIELDS = (
    {"key": "company_name", "label": "企业名称", "level": "company", "column": "name"},
    {"key": "credit_code", "label": "统一社会信用代码", "level": "company", "column": "credit_code"},
    {"key": "industry_direction", "label": "产业方向", "level": "company", "column": "industry_direction"},
    {"key": "membership_tier", "label": "会籍档位", "level": "company", "column": "membership_tier"},
    {"key": "contact_name", "label": "联系人姓名", "level": "contact", "column": "name"},
    {"key": "contact_phone", "label": "联系人手机号", "level": "contact", "column": "phone"},
)


def ratio(non_empty: int, total: int) -> Decimal:
    if total <= 0:
        return Decimal("0.000000")
    return (Decimal(non_empty) / Decimal(total)).quantize(Decimal(1).scaleb(-RATIO_PLACES))


def compute_completeness(session: Session, job_id: str) -> dict:
    """Aggregate non-null counts for the six key fields of one import job."""
    company_scope = Company.import_job_id == job_id
    contact_scope = Contact.import_job_id == job_id

    companies_total = session.scalar(select(func.count()).select_from(Company).where(company_scope)) or 0
    contacts_total = session.scalar(select(func.count()).select_from(Contact).where(contact_scope)) or 0

    company_counts = session.execute(
        select(
            func.count(Company.name),
            func.count(Company.credit_code),
            func.count(Company.industry_direction),
            func.count(Company.membership_tier),
        ).where(company_scope)
    ).one()
    contact_counts = session.execute(
        select(func.count(Contact.name), func.count(Contact.phone)).where(contact_scope)
    ).one()

    by_level = {
        "company": dict(zip(("name", "credit_code", "industry_direction", "membership_tier"), (int(v) for v in company_counts))),
        "contact": dict(zip(("name", "phone"), (int(v) for v in contact_counts))),
    }
    denominators = {"company": int(companies_total), "contact": int(contacts_total)}

    fields: list[dict] = []
    non_empty_total = 0
    expected_total = 0
    for spec in KEY_FIELDS:
        non_empty = by_level[spec["level"]][spec["column"]]
        total = denominators[spec["level"]]
        non_empty_total += non_empty
        expected_total += total
        fields.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "level": spec["level"],
                "non_empty": non_empty,
                "total": total,
                "ratio": str(ratio(non_empty, total)),
            }
        )

    return {
        "denominators": {"companies": denominators["company"], "contacts": denominators["contact"]},
        "fields": fields,
        "overall": {
            "non_empty": non_empty_total,
            "total": expected_total,
            "ratio": str(ratio(non_empty_total, expected_total)),
        },
    }
