from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from .normalization import normalize_text


@dataclass(frozen=True)
class SourceProgram:
    source_key: str
    title_en: str
    title_fr: str
    short_description_en: str
    short_description_fr: str
    long_description_en: str
    long_description_fr: str
    organization_en: str
    organization_fr: str
    organization_url_en: str
    organization_url_fr: str
    normalized_title_en: str
    normalized_title_fr: str


def _cell(value: object) -> str:
    return "" if value is None else str(value).strip()


def load_source_programs(path: Path) -> list[SourceProgram]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    rows = list(sheet.iter_rows(values_only=True))
    header_row = [_cell(value) for value in rows[0]]
    data_rows = rows[2:]

    programs: list[SourceProgram] = []
    for row in data_rows:
        if not row or not any(row):
            continue
        record = dict(zip(header_row, [_cell(value) for value in row]))
        title_en = record.get("Title  - English", "")
        title_fr = record.get("Title - French", "")
        if not title_en:
            continue
        programs.append(
            SourceProgram(
                source_key=normalize_text(title_en) or title_en,
                title_en=title_en,
                title_fr=title_fr,
                short_description_en=record.get("Short Description - English", ""),
                short_description_fr=record.get("Short Description - French", ""),
                long_description_en=record.get("Long Description - English", ""),
                long_description_fr=record.get("Long Description - French", ""),
                organization_en=record.get("Organization - English", ""),
                organization_fr=record.get("Organization - French", ""),
                organization_url_en=record.get("Organization URL - English", ""),
                organization_url_fr=record.get("Organization URL - French", ""),
                normalized_title_en=normalize_text(title_en),
                normalized_title_fr=normalize_text(title_fr),
            )
        )
    return programs

