"""Minimal, dependency-light reader for legacy member workbooks."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


class ExcelReadError(ValueError):
    """Raised when a workbook cannot be parsed into sheet tables."""


@dataclass(frozen=True)
class DataRow:
    """One data row with its original 1-based worksheet row number."""

    number: int
    values: tuple[object, ...]


@dataclass(frozen=True)
class SheetData:
    name: str
    headers: tuple[str, ...]
    rows: tuple[DataRow, ...]

    def column_index(self, column: str) -> int | None:
        try:
            return self.headers.index(column)
        except ValueError:
            return None

    def value(self, row: DataRow, column: str | None) -> object:
        """Raw cell value for *column*, or ``None`` when unmapped/absent."""
        if not column:
            return None
        index = self.column_index(column)
        if index is None or index >= len(row.values):
            return None
        return row.values[index]


def _is_blank(values: tuple[object, ...]) -> bool:
    return all(value is None or (isinstance(value, str) and not value.strip()) for value in values)


def read_workbook(path: Path) -> dict[str, SheetData]:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated types
        raise ExcelReadError(str(exc)) from exc

    sheets: dict[str, SheetData] = {}
    try:
        for worksheet in workbook.worksheets:
            rows = [tuple(cell for cell in raw) for raw in worksheet.iter_rows(values_only=True)]
            while rows and _is_blank(rows[-1]):
                rows.pop()
            if not rows:
                sheets[worksheet.title] = SheetData(worksheet.title, (), ())
                continue
            headers = tuple("" if cell is None else str(cell).strip() for cell in rows[0])
            if len({header for header in headers if header}) != len([h for h in headers if h]):
                raise ExcelReadError(f"工作表「{worksheet.title}」表头存在重复列")
            data_rows: list[DataRow] = []
            for offset, values in enumerate(rows[1:], start=2):
                if _is_blank(values):
                    continue
                data_rows.append(DataRow(number=offset, values=values))
            sheets[worksheet.title] = SheetData(worksheet.title, headers, tuple(data_rows))
    finally:
        workbook.close()

    if not sheets:
        raise ExcelReadError("工作簿不含任何工作表")
    return sheets
