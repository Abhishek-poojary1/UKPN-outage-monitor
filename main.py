from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from src.excel_reader import read_existing_outages, read_sites_from_workbook
from src.excel_updater import (
    MonitoringLogEntry,
    WorkbookLockedError,
    update_workbook,
)
from src.incident_tracker import track_incidents
from src.logger import setup_logger
from src.outage_processor import process_outages
from src.postcode_matcher import match_outages_to_sites
from src.scheduler import ConcurrentExecutionError, execution_lock
from src.ukpn_api import SOURCE_LIMITATIONS, UKPNApiClient


def load_config(config_path: Path) -> dict[str, Any]:
    """Load JSON configuration and resolve relative paths against project root."""
    with config_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)

    base_dir = config_path.resolve().parent
    for key in ("workbook_path", "backup_dir", "log_dir", "lock_file"):
        if key in cfg and cfg[key]:
            p = Path(cfg[key])
            if not p.is_absolute():
                cfg[key] = str((base_dir / p).resolve())
    return cfg


def print_terminal_report(
    execution_time: str,
    api_status: str,
    total_records: int,
    planned_outages: int,
    unplanned_outages: int,
    active_incidents: int,
    restored_incidents: int,
    matched_sites: int,
    new_incidents: int,
    updated_incidents: int,
    duration_str: str,
    excel_status: str,
) -> None:
    """Print the standardized terminal monitoring summary."""
    print("UKPN OUTAGE MONITOR")
    print("-" * 30)
    print(f"Execution Time: {execution_time}")
    print(f"API Status: {api_status}")
    print(f"Total Outage Records: {total_records}")
    print(f"Planned Outages: {planned_outages}")
    print(f"Unplanned Outages: {unplanned_outages}")
    print(f"Active Incidents: {active_incidents}")
    print(f"Restored Incidents: {restored_incidents}")
    print(f"Matched Network Sites: {matched_sites}")
    print(f"New Incidents: {new_incidents}")
    print(f"Updated Incidents: {updated_incidents}")
    print(f"Execution Duration: {duration_str}")
    print(f"Excel Update Status: {excel_status}")
    print("-" * 30)
    print(f"Note: {SOURCE_LIMITATIONS}")


def run_monitoring_cycle(cfg: dict[str, Any]) -> int:
    """Execute one full monitoring, matching, and Excel update cycle."""
    start_ts = time.monotonic()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    logger = setup_logger(
        log_dir=cfg.get("log_dir", "logs"),
        log_level=cfg.get("log_level", "INFO"),
    )

    api_cfg = cfg.get("ukpn_api", {})
    sheets_cfg = cfg.get("sheets", {})
    wb_path = Path(cfg["workbook_path"])

    try:
        with execution_lock(cfg.get("lock_file", "data/ukpn_monitor.lock")):
            logger.info("Starting UKPN outage monitoring cycle")

            # 1. Read sites & existing tracked incidents first
            sites, _ = read_sites_from_workbook(
                workbook_path=wb_path,
                sheet_name=cfg.get("site_sheet_name", "Siteinfo"),
                postcode_column=cfg.get("postcode_column", "Site_Postcode"),
                site_id_column=cfg.get("site_id_column", "Site ID"),
                configured_header_row=cfg.get("header_row"),
            )
            previous_incidents = read_existing_outages(
                workbook_path=wb_path,
                outages_sheet_name=sheets_cfg.get("outages_sheet", "UKPN Outages"),
            )

            # 2. Fetch live outages from UKPN API
            client = UKPNApiClient(
                base_url=api_cfg.get("base_url"),
                page_limit=api_cfg.get("page_limit", 100),
                timeout_seconds=api_cfg.get("timeout_seconds", 20),
                retry_count=api_cfg.get("retry_count", 3),
                retry_backoff_seconds=api_cfg.get("retry_backoff_seconds", 2.0),
                logger=logger,
            )
            api_result = client.fetch_all_incidents()
            duration_str = f"{time.monotonic() - start_ts:.2f}s"

            if not api_result.success:
                # Never erase existing workbook data or mark sites Normal on API failure
                log_entry = MonitoringLogEntry(
                    check_timestamp=now_str,
                    execution_status="FAILED",
                    api_response_status=api_result.api_status,
                    records_retrieved=0,
                    active_incidents=0,
                    planned_incidents=0,
                    unplanned_incidents=0,
                    matched_sites=0,
                    execution_duration=duration_str,
                    error_details=api_result.error or "Unknown API error",
                )
                excel_status = "Skipped site updates (API failed; Monitoring Log updated)"
                try:
                    update_workbook(
                        workbook_path=wb_path,
                        backup_dir=cfg.get("backup_dir", "data/backups"),
                        site_sheet_name=cfg.get("site_sheet_name", "Siteinfo"),
                        postcode_column=cfg.get("postcode_column", "Site_Postcode"),
                        site_id_column=cfg.get("site_id_column", "Site ID"),
                        configured_header_row=cfg.get("header_row"),
                        site_updates=[],
                        incidents=[],
                        history_entries=[],
                        log_entry=log_entry,
                        outages_sheet_name=sheets_cfg.get("outages_sheet", "UKPN Outages"),
                        history_sheet_name=sheets_cfg.get("history_sheet", "Outage History"),
                        monitoring_log_sheet_name=sheets_cfg.get(
                            "monitoring_log_sheet", "Monitoring Log"
                        ),
                        update_sites_and_outages=False,
                    )
                except Exception as exc:
                    excel_status = f"Failed to write Monitoring Log: {exc}"
                    logger.error(excel_status)

                print_terminal_report(
                    execution_time=now_str,
                    api_status=f"{api_result.api_status}: {api_result.error}",
                    total_records=0,
                    planned_outages=0,
                    unplanned_outages=0,
                    active_incidents=0,
                    restored_incidents=0,
                    matched_sites=0,
                    new_incidents=0,
                    updated_incidents=0,
                    duration_str=duration_str,
                    excel_status=excel_status,
                )
                return 1

            # 3. Process outages & match postcodes
            outages, stats = process_outages(api_result.records, include_clusters=False)
            matches = match_outages_to_sites(sites, outages)
            tracking = track_incidents(
                previous_incidents=previous_incidents,
                current_outages=outages,
                sites=sites,
                matches=matches,
                check_timestamp=now_str,
            )

            duration_str = f"{time.monotonic() - start_ts:.2f}s"
            log_entry = MonitoringLogEntry(
                check_timestamp=now_str,
                execution_status="SUCCESS",
                api_response_status=api_result.api_status,
                records_retrieved=stats["total_incidents"],
                active_incidents=stats["active_incidents"],
                planned_incidents=stats["planned_active"],
                unplanned_incidents=stats["unplanned_active"],
                matched_sites=tracking.matched_sites_count,
                execution_duration=duration_str,
                error_details="",
            )

            backup_path = update_workbook(
                workbook_path=wb_path,
                backup_dir=cfg.get("backup_dir", "data/backups"),
                site_sheet_name=cfg.get("site_sheet_name", "Siteinfo"),
                postcode_column=cfg.get("postcode_column", "Site_Postcode"),
                site_id_column=cfg.get("site_id_column", "Site ID"),
                configured_header_row=cfg.get("header_row"),
                site_updates=tracking.site_updates,
                incidents=tracking.incidents,
                history_entries=tracking.history_entries,
                log_entry=log_entry,
                outages_sheet_name=sheets_cfg.get("outages_sheet", "UKPN Outages"),
                history_sheet_name=sheets_cfg.get("history_sheet", "Outage History"),
                monitoring_log_sheet_name=sheets_cfg.get(
                    "monitoring_log_sheet", "Monitoring Log"
                ),
                update_sites_and_outages=True,
            )
            logger.info(
                "Cycle complete: %d incidents, %d matched sites, backup=%s",
                stats["total_incidents"],
                tracking.matched_sites_count,
                backup_path,
            )
            print_terminal_report(
                execution_time=now_str,
                api_status=api_result.api_status,
                total_records=stats["total_incidents"],
                planned_outages=stats["planned_active"],
                unplanned_outages=stats["unplanned_active"],
                active_incidents=stats["active_incidents"],
                restored_incidents=stats["restored_incidents"],
                matched_sites=tracking.matched_sites_count,
                new_incidents=tracking.new_incidents_count,
                updated_incidents=tracking.updated_incidents_count,
                duration_str=duration_str,
                excel_status=f"Updated (backup: {backup_path.name})",
            )
            return 0

    except ConcurrentExecutionError as exc:
        logger.warning("%s", exc)
        print(f"Skipped: {exc}", file=sys.stderr)
        return 2
    except WorkbookLockedError as exc:
        logger.error("Workbook locked: %s", exc)
        print(f"Workbook locked: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        logger.exception("Unhandled error during monitoring cycle: %s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def inspect_workbook(cfg: dict[str, Any]) -> int:
    """Inspect and print summary of the configured Excel workbook."""
    sites, info = read_sites_from_workbook(
        workbook_path=cfg["workbook_path"],
        sheet_name=cfg.get("site_sheet_name", "Siteinfo"),
        postcode_column=cfg.get("postcode_column", "Site_Postcode"),
        site_id_column=cfg.get("site_id_column", "Site ID"),
        configured_header_row=cfg.get("header_row"),
    )
    print(f"Worksheets: {info.sheet_names}")
    print(f"Target Sheet: {info.target_sheet} (Header Row: {info.header_row})")
    print(f"Postcode Column: {info.postcode_column} | Site ID Column: {info.site_id_column}")
    print(f"Total Site Rows: {info.total_rows}")
    print(f"Valid Postcodes: {info.valid_postcodes}")
    print(f"Blank/Invalid Postcodes: {info.blank_or_invalid_postcodes}")
    print(f"Duplicate Site IDs: {info.duplicate_site_ids}")
    print(f"Sample Sites: {[(s.site_id, s.normalized_postcode) for s in sites[:5]]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="UKPN Network Site Power Outage Monitor")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent / "config.json"),
        help="Path to config.json",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single monitoring check and exit",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Inspect the configured Excel workbook and exit",
    )
    args = parser.parse_args()
    cfg = load_config(Path(args.config))

    if args.inspect:
        return inspect_workbook(cfg)
    return run_monitoring_cycle(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
