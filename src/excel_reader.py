from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl

from src.incident_tracker import TrackedIncident
from src.postcode_matcher import (
    SiteRecord,
    extract_postcode_sector,
    normalize_postcode,
)

POSTCODE_HEADER_CANDIDATES = (
    "site_postcode",
    "site postcode",
    "postcode",
    "post code",
)


@dataclass
class WorkbookInspection:
    """Summary of an inspected Excel workbook."""

    sheet_names: list[str]
    target_sheet: str
    header_row: int
    headers: list[str]
    postcode_column: str
    site_id_column: str
    total_rows: int
    valid_postcodes: int
    blank_or_invalid_postcodes: int
    duplicate_site_ids: int


def _norm_header(val: Any) -> str:
    return str(val or "").strip().lower()


def find_header_row_and_columns(
    ws: openpyxl.worksheet.worksheet.Worksheet,
    preferred_postcode_col: str = "Site_Postcode",
    preferred_site_id_col: str = "Site ID",
    configured_header_row: int | None = None,
    max_scan_rows: int = 30,
) -> tuple[int, dict[str, int], str, str]:
    """Locate the header row and map header names to 1-based column indices."""
    rows_to_check = (
        [configured_header_row]
        if configured_header_row is not None
        else list(range(1, min(ws.max_row, max_scan_rows) + 1))
    )

    pref_pc_norm = _norm_header(preferred_postcode_col)
    pref_id_norm = _norm_header(preferred_site_id_col)

    for row_idx in rows_to_check:
        row_vals = [ws.cell(row=row_idx, column=c).value for c in range(1, ws.max_column + 1)]
        col_map: dict[str, int] = {}
        norm_to_orig: dict[str, str] = {}
        for col_idx, val in enumerate(row_vals, start=1):
            if val is None:
                continue
            text = str(val).strip()
            if not text:
                continue
            col_map[text] = col_idx
            norm_to_orig[_norm_header(text)] = text

        if not col_map:
            continue

        matched_pc = norm_to_orig.get(pref_pc_norm)
        if not matched_pc:
            for cand in POSTCODE_HEADER_CANDIDATES:
                if cand in norm_to_orig:
                    matched_pc = norm_to_orig[cand]
                    break

        if matched_pc:
            matched_id = (
                norm_to_orig.get(pref_id_norm)
                or norm_to_orig.get("site id")
                or norm_to_orig.get("mbnl site id")
                or norm_to_orig.get("cell id")
                or next(iter(col_map.keys()))
            )
            return row_idx, col_map, matched_pc, matched_id

    raise ValueError(
        f"Could not locate postcode header '{preferred_postcode_col}' in sheet '{ws.title}'"
    )


def read_sites_from_workbook(
    workbook_path: str | Path,
    sheet_name: str = "Siteinfo",
    postcode_column: str = "Site_Postcode",
    site_id_column: str = "Site ID",
    configured_header_row: int | None = None,
) -> tuple[list[SiteRecord], WorkbookInspection]:
    """Read site records and inspection metadata from an Excel workbook."""
    path = Path(workbook_path)
    if not path.exists():
        raise FileNotFoundError(f"Workbook not found: {path}")

    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    try:
        if sheet_name not in wb.sheetnames:
            raise ValueError(
                f"Worksheet '{sheet_name}' not found. Available: {wb.sheetnames}"
            )
        ws = wb[sheet_name]
        header_row, col_map, actual_pc_col, actual_id_col = find_header_row_and_columns(
            ws,
            preferred_postcode_col=postcode_column,
            preferred_site_id_col=site_id_column,
            configured_header_row=configured_header_row,
        )

        pc_col_idx = col_map[actual_pc_col]
        id_col_idx = col_map[actual_id_col]
        name_col_idx = (
            col_map.get("Site Type - Site Name")
            or col_map.get("Site Name")
            or col_map.get("Site name")
        )

        sites: list[SiteRecord] = []
        seen_ids: set[str] = set()
        duplicate_count = 0
        valid_pc_count = 0
        invalid_pc_count = 0

        for r in range(header_row + 1, ws.max_row + 1):
            raw_id = ws.cell(row=r, column=id_col_idx).value
            raw_pc = ws.cell(row=r, column=pc_col_idx).value
            if raw_id is None and raw_pc is None:
                continue

            site_id = str(raw_id or f"ROW-{r}").strip()
            if site_id in seen_ids:
                duplicate_count += 1
            seen_ids.add(site_id)

            norm_pc = normalize_postcode(raw_pc)
            if norm_pc:
                valid_pc_count += 1
            else:
                invalid_pc_count += 1

            site_name = (
                str(ws.cell(row=r, column=name_col_idx).value or "").strip()
                if name_col_idx
                else ""
            )

            sites.append(
                SiteRecord(
                    row_index=r,
                    site_id=site_id,
                    raw_postcode=str(raw_pc or "").strip(),
                    normalized_postcode=norm_pc,
                    postcode_sector=extract_postcode_sector(norm_pc),
                    site_name=site_name,
                )
            )

        inspection = WorkbookInspection(
            sheet_names=list(wb.sheetnames),
            target_sheet=sheet_name,
            header_row=header_row,
            headers=list(col_map.keys()),
            postcode_column=actual_pc_col,
            site_id_column=actual_id_col,
            total_rows=len(sites),
            valid_postcodes=valid_pc_count,
            blank_or_invalid_postcodes=invalid_pc_count,
            duplicate_site_ids=duplicate_count,
        )
        return sites, inspection
    finally:
        wb.close()


def read_existing_outages(
    workbook_path: str | Path,
    outages_sheet_name: str = "UKPN Outages",
) -> dict[str, TrackedIncident]:
    """Load previously tracked incidents from the UKPN Outages worksheet if it exists."""
    path = Path(workbook_path)
    if not path.exists():
        return {}

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if outages_sheet_name not in wb.sheetnames:
            return {}
        ws = wb[outages_sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            return {}

        headers = [str(h or "").strip() for h in rows[0]]
        idx = {h: i for i, h in enumerate(headers)}
        if "Incident ID" not in idx:
            return {}

        existing: dict[str, TrackedIncident] = {}
        for row in rows[1:]:
            inc_id = str(row[idx["Incident ID"]] or "").strip()
            if not inc_id:
                continue

            def _get(col: str, default: str = "") -> str:
                i = idx.get(col)
                if i is None or i >= len(row) or row[i] is None:
                    return default
                return str(row[i]).strip()

            try:
                cust = int(_get("Customers Affected", "0") or 0)
            except ValueError:
                cust = 0
            try:
                site_cnt = int(_get("Matched Site Count", "0") or 0)
            except ValueError:
                site_cnt = 0

            existing[inc_id] = TrackedIncident(
                incident_id=inc_id,
                outage_type=_get("Outage Type"),
                status=_get("Status"),
                description=_get("Incident Description"),
                creation_date=_get("Creation Date"),
                affected_postcodes=_get("Affected Postcodes"),
                full_postcodes=_get("Full Postcodes"),
                customers_affected=cust,
                expected_restoration=_get("Expected Restoration"),
                actual_restoration=_get("Actual Restoration"),
                operating_zone=_get("Operating Region"),
                matched_site_count=site_cnt,
                matched_site_ids=_get("Matched Site IDs"),
                last_checked=_get("Last Checked"),
            )
        return existing
    finally:
        wb.close()
