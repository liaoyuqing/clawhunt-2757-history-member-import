"""Parity between the system report and the independent calculator (AC2/AC3)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.completeness_check import compare, compute, main as check_main, ratio_of


def test_independent_script_does_not_reuse_the_service() -> None:
    source = (Path(__file__).resolve().parents[1] / "scripts" / "completeness_check.py").read_text(
        encoding="utf-8"
    )
    assert "memberspace" not in source
    assert "from memberspace" not in source
    assert "openpyxl" in source


def test_computed_counts_match_the_manifest(workbook_path, manifest) -> None:
    computed = compute(workbook_path)
    counts = computed["counts"]
    assert counts["company_rows"] == 100
    assert counts["contact_rows"] == 260
    assert counts["companies_imported"] == 92
    assert counts["companies_rejected"] == 8
    assert counts["contacts_imported"] == 260
    assert counts["contacts_missing_phone"] == 6
    rejected = {(item["row"], item["reason_code"]) for item in computed["rejected_rows"]}
    expected = {
        (item["row"], item["reason_code"])
        for item in manifest["company_expectations"]
        if item["status"] == "rejected"
    }
    assert rejected == expected


def test_independent_script_derives_its_own_denominators(workbook_path) -> None:
    """The independent side re-decides validity/duplicates; denominators are 92/260."""
    computed = compute(workbook_path)
    fields = {field["key"]: field for field in computed["completeness"]["fields"]}
    assert computed["counts"]["company_rows"] == 100  # source workbook rows
    assert computed["counts"]["companies_rejected"] == 8  # 5 invalid codes + 3 duplicates
    assert computed["counts"]["companies_imported"] == 92
    assert fields["company_name"]["total"] == 92
    assert fields["contact_name"]["total"] == 260
    assert fields["contact_phone"]["non_empty"] == 254


def test_parity_with_the_system_report_is_exact(import_run) -> None:
    computed = compute(Path(import_run["workbook_path"]))
    checks, diffs = compare(computed, import_run["report"])
    assert diffs == []
    names = {check["name"] for check in checks}
    assert "counts.companies_imported" in names
    assert "completeness.contact_phone.ratio" in names
    assert "completeness.overall.ratio" in names
    assert "errors.rows" in names


def test_ratio_rounding_is_six_decimals_half_up() -> None:
    assert ratio_of(254, 260) == "0.976923"
    assert ratio_of(882, 888) == "0.993243"
    assert ratio_of(1, 3) == "0.333333"
    assert ratio_of(0, 0) == "0.000000"


def test_negative_control_detects_a_single_row_difference(import_run) -> None:
    computed = compute(Path(import_run["workbook_path"]))
    tampered = json.loads(json.dumps(import_run["report"]))
    tampered["counts"]["companies_imported"] = 91
    for field in tampered["completeness"]["fields"]:
        if field["key"] == "contact_phone":
            field["ratio"] = "0.980000"
    checks, diffs = compare(computed, tampered)
    names = {diff["name"] for diff in diffs}
    assert "counts.companies_imported" in names
    assert "completeness.contact_phone.ratio" in names
    assert not all(check["ok"] for check in checks)


def test_cli_exit_code_and_json_output(workbook_path, import_run, tmp_path) -> None:
    good = tmp_path / "good-report.json"
    good.write_text(json.dumps(import_run["report"], ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "check.json"
    assert check_main(["--workbook", str(workbook_path), "--report", str(good), "--json-out", str(out), "--quiet"]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["diffs"] == []

    tampered = json.loads(json.dumps(import_run["report"]))
    tampered["completeness"]["overall"]["ratio"] = "0.990000"
    bad = tmp_path / "bad-report.json"
    bad.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    assert check_main(["--workbook", str(workbook_path), "--report", str(bad), "--quiet"]) == 1


def test_cli_rejects_a_missing_report(workbook_path, tmp_path) -> None:
    with pytest.raises(SystemExit):
        check_main(["--workbook", str(workbook_path), "--report", str(tmp_path / "nope.json")])
