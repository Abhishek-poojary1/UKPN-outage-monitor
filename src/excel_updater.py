from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

from src.excel_reader import find_header_row_and_columns
from src.history_manager import HistoryEntry
from src.incident_tracker import SiteStatusUpdate, TrackedIncident

SITE_STATUS_COLUMNS = [
    "Power Status",
    "UKPN Incident ID",
    "Outage Type",
    "Outage Start",
    "Expected Restoration",
    "Actual Restoration",
    "Customers Affected",
    "Last Checked",
    "UKPN Match Type",
]

UKPN_OUTAGES_HEADERS = [
    "Incident ID",
    "Outage Type",
    "Status",
    "Incident Description",
    "Creation Date",
    "Affected Postcodes",
    "Full Postcodes",
    "Customers Affected",
    "Expected Restoration",
    "Actual Restoration",
    "Operating Region",
    "Matched Site Count",
    "Matched Site IDs",
    "Last Checked",
]

OUTAGE_HISTORY_HEADERS = [
    "Detection Timestamp",
    "Incident ID",
    "Site ID",
    "Site Postcode",
    "Previous Status",
    "New Status",
    "Outage Type",
    "Expected Restoration",
    "Match Type",
    "Change Description",
]

MONITORING_LOG_HEADERS = [
    "Check Timestamp",
    "Execution Status",
    "API Response Status",
    "Number of Records Retrieved",
    "Number of Active Incidents",
    "Number of Planned Incidents",
    "Number of Unplanned Incidents",
    "Number of Matched Sites",
    "Execution Duration",
    "Error Details",
]

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True)


@dataclass
class MonitoringLogEntry:
    check_timestamp: str
    execution_status: str
    api_response_status: str
    records_retrieved: int
    active_incidents: int
    planned_incidents: int
    unplanned_incidents: int
    matched_sites: int
    execution_duration: str
    error_details: str = ""


class WorkbookLockedError(RuntimeError):
    """Raised when the target Excel workbook appears open or locked."""


def check_workbook_not_locked(workbook_path: Path) -> None:
    """Detect Excel lock files (~$...) or unwritable target files."""
    if not workbook_path.exists():
        raise FileNotFoundError(f"Workbook not found: {workbook_path}")

    lock_file = workbook_path.parent / f"~${workbook_path.name}"
    if lock_file.exists():
        raise WorkbookLockedError(
            f"Excel lock file detected ({lock_file.name}); close Excel before updating."
        )

    if not os.access(workbook_path, os.W_OK):
        raise WorkbookLockedError(f"Workbook is not writable: {workbook_path}")


def create_backup(workbook_path: Path, backup_dir: Path) -> Path:
    """Create a timestamped backup copy of the workbook before updating."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"{workbook_path.stem}_backup_{stamp}{workbook_path.suffix}"
    dest = backup_dir / backup_name
    shutil.copy2(workbook_path, dest)
    return dest


def _ensure_sheet_with_headers(
    wb: openpyxl.Workbook, sheet_name: str, headers: list[str]
) -> openpyxl.worksheet.worksheet.Worksheet:
    if sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        if ws.max_row == 1 and ws.cell(row=1, column=1).value is None:
            for c_idx, h in enumerate(headers, start=1):
                cell = ws.cell(row=1, column=c_idx, value=h)
                cell.fill = _HEADER_FILL
                cell.font = _HEADER_FONT
        return ws

    ws = wb.create_sheet(title=sheet_name)
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
    return ws


def _safe_save_workbook(wb: openpyxl.Workbook, target_path: Path) -> None:
    """Save workbook to a temporary file in the same directory, then atomically replace."""
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".tmp_{target_path.stem}_",
        suffix=target_path.suffix,
        dir=str(target_path.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        wb.save(tmp_path)
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def update_workbook(
    workbook_path: str | Path,
    backup_dir: str | Path,
    site_sheet_name: str,
    postcode_column: str,
    site_id_column: str,
    configured_header_row: int | None,
    site_updates: list[SiteStatusUpdate],
    incidents: list[TrackedIncident],
    history_entries: list[HistoryEntry],
    log_entry: MonitoringLogEntry,
    outages_sheet_name: str = "UKPN Outages",
    history_sheet_name: str = "Outage History",
    monitoring_log_sheet_name: str = "Monitoring Log",
    update_sites_and_outages: bool = True,
) -> Path:
    """Safely back up and update the Excel workbook, preserving existing sheets and formulas."""
    wb_path = Path(workbook_path)
    check_workbook_not_locked(wb_path)
    backup_path = create_backup(wb_path, Path(backup_dir))

    wb = openpyxl.load_workbook(wb_path)
    try:
        if update_sites_and_outages:
            if site_sheet_name not in wb.sheetnames:
                raise ValueError(f"Worksheet '{site_sheet_name}' not found in {wb_path}")
            ws_sites = wb[site_sheet_name]
            header_row, col_map, _, _ = find_header_row_and_columns(
                ws_sites,
                preferred_postcode_col=postcode_column,
                preferred_site_id_col=site_id_column,
                configured_header_row=configured_header_row,
            )

            # Append missing status columns to the right without overwriting existing columns
            next_col = max(col_map.values(), default=ws_sites.max_column) + 1
            for col_name in SITE_STATUS_COLUMNS:
                if col_name not in col_map:
                    cell = ws_sites.cell(row=header_row, column=next_col, value=col_name)
                    cell.fill = _HEADER_FILL
                    cell.font = _HEADER_FONT
                    col_map[col_name] = next_col
                    next_col += 1

            for upd in site_updates:
                r = upd.row_index
                ws_sites.cell(row=r, column=col_map["Power Status"], value=upd.power_status)
                ws_sites.cell(row=r, column=col_map["UKPN Incident ID"], value=upd.incident_ids)
                ws_sites.cell(row=r, column=col_map["Outage Type"], value=upd.outage_type)
                ws_sites.cell(row=r, column=col_map["Outage Start"], value=upd.outage_start)
                ws_sites.cell(
                    row=r,
                    column=col_map["Expected Restoration"],
                    value=upd.expected_restoration,
                )
                ws_sites.cell(
                    row=r,
                    column=col_map["Actual Restoration"],
                    value=upd.actual_restoration,
                )
                ws_sites.cell(
                    row=r,
                    column=col_map["Customers Affected"],
                    value=upd.customers_affected,
                )
                ws_sites.cell(row=r, column=col_map["Last Checked"], value=upd.last_checked)
                ws_sites.cell(row=r, column=col_map["UKPN Match Type"], value=upd.match_type)

            # Rewrite UKPN Outages sheet cleanly with deduplicated tracked incidents
            ws_outages = _ensure_sheet_with_headers(wb, outages_sheet_name, UKPN_OUTAGES_HEADERS)
            if ws_outages.max_row > 1:
                ws_outages.delete_rows(2, ws_outages.max_row - 1)
            for row_idx, inc in enumerate(incidents, start=2):
                ws_outages.cell(row=row_idx, column=1, value=inc.incident_id)
                ws_outages.cell(row=row_idx, column=2, value=inc.outage_type)
                ws_outages.cell(row=row_idx, column=3, value=inc.status)
                ws_outages.cell(row=row_idx, column=4, value=inc.description)
                ws_outages.cell(row=row_idx, column=5, value=inc.creation_date)
                ws_outages.cell(row=row_idx, column=6, value=inc.affected_postcodes)
                ws_outages.cell(row=row_idx, column=7, value=inc.full_postcodes)
                ws_outages.cell(row=row_idx, column=8, value=inc.customers_affected)
                ws_outages.cell(row=row_idx, column=9, value=inc.expected_restoration)
                ws_outages.cell(row=row_idx, column=10, value=inc.actual_restoration)
                ws_outages.cell(row=row_idx, column=11, value=inc.operating_zone)
                ws_outages.cell(row=row_idx, column=12, value=inc.matched_site_count)
                ws_outages.cell(row=row_idx, column=13, value=inc.matched_site_ids)
                ws_outages.cell(row=row_idx, column=14, value=inc.last_checked)

            # Append new Outage History entries
            ws_hist = _ensure_sheet_with_headers(wb, history_sheet_name, OUTAGE_HISTORY_HEADERS)
            for entry in history_entries:
                ws_hist.append(
                    [
                        entry.detection_timestamp,
                        entry.incident_id,
                        entry.site_id,
                        entry.site_postcode,
                        entry.previous_status,
                        entry.new_status,
                        entry.outage_type,
                        entry.expected_restoration,
                        entry.match_type,
                        entry.change_description,
                    ]
                )

        # Always append Monitoring Log (including failed runs)
        ws_log = _ensure_sheet_with_headers(wb, monitoring_log_sheet_name, MONITORING_LOG_HEADERS)
        ws_log.append(
            [
                log_entry.check_timestamp,
                log_entry.execution_status,
                log_entry.api_response_status,
                log_entry.records_retrieved,
                log_entry.active_incidents,
                log_entry.planned_incidents,
                log_entry.unplanned_incidents,
                log_entry.matched_sites,
                log_entry.execution_duration,
                log_entry.error_details,
            ]
        )

        _safe_save_workbook(wb, wb_path)
        return backup_path
    finally:
        wb.close()
