from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import openpyxl
import pytest

from main import load_config, run_monitoring_cycle
from src.excel_reader import read_existing_outages, read_sites_from_workbook
from src.incident_tracker import track_incidents
from src.outage_processor import OutageRecord, process_outages
from src.postcode_matcher import (
    EXACT_MATCH,
    SECTOR_MATCH,
    SiteRecord,
    extract_postcode_sector,
    match_outages_to_sites,
    normalize_postcode,
)
from src.sample_workbook import create_sample_workbook
from src.ukpn_api import UKPNApiClient, UKPNApiResult


def _make_outage(
    incident_id: str,
    outage_type: str = "Unplanned",
    status: str = "Active",
    full_postcodes: list[str] | None = None,
    affected_sectors: list[str] | None = None,
    is_restored: bool = False,
    expected_restoration: str | None = "2026-12-04T18:00:00",
    actual_restoration: str | None = None,
    customers_affected: int = 12,
) -> OutageRecord:
    return OutageRecord(
        incident_id=incident_id,
        outage_type=outage_type,
        status=status,
        description="Test outage description",
        creation_date="2026-12-04T10:00:00",
        affected_postcodes_raw=";".join(affected_sectors or []),
        full_postcodes_raw=";".join(full_postcodes or []),
        affected_sectors=affected_sectors or [],
        full_postcodes=full_postcodes or [],
        customers_affected=customers_affected,
        expected_restoration=expected_restoration,
        actual_restoration=actual_restoration,
        operating_zone="Croydon Zone",
        is_restored=is_restored,
    )


def _site(row: int, site_id: str, postcode: str) -> SiteRecord:
    norm = normalize_postcode(postcode)
    return SiteRecord(
        row_index=row,
        site_id=site_id,
        raw_postcode=postcode,
        normalized_postcode=norm,
        postcode_sector=extract_postcode_sector(norm),
    )


def test_01_fetch_live_ukpn_api():
    """TEST 1: Fetch outage records from the official UKPN API."""
    client = UKPNApiClient(timeout_seconds=20, retry_count=2)
    result = client.fetch_all_incidents()
    assert result.success is True, f"API fetch failed: {result.error}"
    assert result.total_count > 0
    assert len(result.records) == result.total_count


def test_02_count_planned_and_unplanned_incidents():
    """TEST 2: Display and count planned and unplanned incidents."""
    client = UKPNApiClient(timeout_seconds=20, retry_count=2)
    result = client.fetch_all_incidents()
    assert result.success is True
    outages, stats = process_outages(result.records, include_clusters=False)
    assert stats["total_incidents"] == len(outages)
    assert stats["planned_active"] >= 0
    assert stats["unplanned_active"] >= 0
    assert stats["active_incidents"] == stats["planned_active"] + stats["unplanned_active"]


def test_03_read_siteinfo_and_identify_valid_postcodes(tmp_path: Path):
    """TEST 3: Read Siteinfo sheet and identify valid vs blank/invalid postcodes."""
    wb_path = create_sample_workbook(tmp_path / "sample.xlsx")
    sites, info = read_sites_from_workbook(wb_path, sheet_name="Siteinfo")
    assert info.header_row == 3
    assert info.postcode_column == "Site_Postcode"
    assert info.total_rows == 8
    assert info.valid_postcodes == 6
    assert info.blank_or_invalid_postcodes == 2
    assert any(s.normalized_postcode == "SG3 6SA" for s in sites)


def test_04_exact_postcode_matching():
    """TEST 4: Test exact full-postcode matching."""
    sites = [_site(4, "S1", "  sg36sa "), _site(5, "S2", "TN31 6TW")]
    outages = [
        _make_outage("INC-EXACT-1", full_postcodes=["SG3 6SA"], affected_sectors=["SG3 6"])
    ]
    matches = match_outages_to_sites(sites, outages)
    assert len(matches) == 1
    assert matches[0].site_id == "S1"
    assert matches[0].match_type == EXACT_MATCH


def test_05_postcode_sector_matching():
    """TEST 5: Test postcode-sector matching separately from exact matching."""
    sites = [_site(4, "S1", "SE19 3ZZ")]
    outages = [
        _make_outage(
            "INC-SEC-1",
            full_postcodes=["SE19 3HG"],
            affected_sectors=["SE19 3"],
        )
    ]
    matches = match_outages_to_sites(sites, outages)
    assert len(matches) == 1
    assert matches[0].site_id == "S1"
    assert matches[0].match_type == SECTOR_MATCH


def test_06_one_incident_affecting_multiple_sites():
    """TEST 6: Test an incident affecting multiple sites."""
    sites = [_site(4, "S1", "SE19 3HG"), _site(5, "S2", "SE19 3ZZ")]
    outages = [
        _make_outage(
            "INC-MULTI-SITE",
            full_postcodes=["SE19 3HG"],
            affected_sectors=["SE19 3"],
        )
    ]
    matches = match_outages_to_sites(sites, outages)
    tracking = track_incidents({}, outages, sites, matches, "2026-12-04 12:00:00")
    assert tracking.matched_sites_count == 2
    assert tracking.incidents[0].matched_site_count == 2
    assert tracking.incidents[0].matched_site_ids == "S1, S2"


def test_07_multiple_incidents_affecting_one_site():
    """TEST 7: Test multiple incidents affecting one site."""
    sites = [_site(4, "S1", "SG3 6SA")]
    outages = [
        _make_outage("INC-A", outage_type="Planned", full_postcodes=["SG3 6SA"]),
        _make_outage("INC-B", outage_type="Unplanned", full_postcodes=["SG3 6SA"]),
    ]
    matches = match_outages_to_sites(sites, outages)
    tracking = track_incidents({}, outages, sites, matches, "2026-12-04 12:00:00")
    assert tracking.matched_sites_count == 1
    upd = tracking.site_updates[0]
    assert upd.power_status == "Unplanned Outage"
    assert "INC-A" in upd.incident_ids and "INC-B" in upd.incident_ids


def test_08_restored_incident():
    """TEST 8: Test a restored incident updates status and records history."""
    sites = [_site(4, "S1", "SG3 6SA")]
    active_outage = [_make_outage("INC-R1", status="Active", full_postcodes=["SG3 6SA"])]
    m1 = match_outages_to_sites(sites, active_outage)
    t1 = track_incidents({}, active_outage, sites, m1, "2026-12-04 12:00:00")
    prev = {inc.incident_id: inc for inc in t1.incidents}

    restored_outage = [
        _make_outage(
            "INC-R1",
            status="Restored",
            full_postcodes=["SG3 6SA"],
            is_restored=True,
            actual_restoration="2026-12-04T12:15:00",
        )
    ]
    m2 = match_outages_to_sites(sites, restored_outage)
    t2 = track_incidents(prev, restored_outage, sites, m2, "2026-12-04 12:15:00")
    assert t2.restored_incidents_count == 1
    assert t2.site_updates[0].power_status == "Restored"
    assert any("Active -> Restored" in h.change_description for h in t2.history_entries)


def test_09_missing_incident_not_marked_restored():
    """TEST 9: Test a missing incident is NOT automatically marked Restored."""
    sites = [_site(4, "S1", "SG3 6SA")]
    active_outage = [_make_outage("INC-M1", status="Active", full_postcodes=["SG3 6SA"])]
    m1 = match_outages_to_sites(sites, active_outage)
    t1 = track_incidents({}, active_outage, sites, m1, "2026-12-04 12:00:00")
    prev = {inc.incident_id: inc for inc in t1.incidents}

    # Next cycle: INC-M1 disappears from API feed
    t2 = track_incidents(prev, [], sites, [], "2026-12-04 12:15:00")
    assert t2.missing_incidents_count == 1
    assert t2.incidents[0].status == "Missing from Feed"
    assert t2.site_updates[0].power_status == "Data Unavailable / Unknown"


def test_10_api_failure_preserves_workbook(tmp_path: Path):
    """TEST 10: Test API failure leaves existing workbook data intact and logs failure."""
    wb_path = create_sample_workbook(tmp_path / "sample.xlsx")
    cfg = load_config(Path(__file__).resolve().parent.parent / "config.json")
    cfg["workbook_path"] = str(wb_path)
    cfg["backup_dir"] = str(tmp_path / "backups")
    cfg["log_dir"] = str(tmp_path / "logs")
    cfg["lock_file"] = str(tmp_path / "test.lock")

    failed_result = UKPNApiResult(
        success=False,
        api_status="ERROR",
        error="Simulated network timeout",
    )
    with patch.object(UKPNApiClient, "fetch_all_incidents", return_value=failed_result):
        rc = run_monitoring_cycle(cfg)

    assert rc == 1
    wb = openpyxl.load_workbook(wb_path)
    assert "Monitoring Log" in wb.sheetnames
    assert wb["Monitoring Log"].cell(row=2, column=2).value == "FAILED"
    # Siteinfo should NOT have been overwritten with Normal
    assert wb["Siteinfo"].cell(row=3, column=19).value is None
    wb.close()


def test_11_backup_and_preserve_sheets_and_formulas(tmp_path: Path):
    """TEST 11: Test Excel backup creation and preservation of existing sheets and formulas."""
    wb_path = create_sample_workbook(tmp_path / "sample.xlsx")
    cfg = load_config(Path(__file__).resolve().parent.parent / "config.json")
    cfg["workbook_path"] = str(wb_path)
    cfg["backup_dir"] = str(tmp_path / "backups")
    cfg["log_dir"] = str(tmp_path / "logs")
    cfg["lock_file"] = str(tmp_path / "test.lock")

    mock_records = [
        {
            "incidentreference": "INCD-TEST-11",
            "powercuttype": "Planned",
            "incidenttypename": "Planned",
            "statusid": 1,
            "creationdatetime": "2026-12-04T09:00:00",
            "postcodesaffected": "SG3 6",
            "fullpostcodedata": "SG36SA",
            "nocustomeraffected": 25,
            "estimatedrestorationdate": "2026-12-04T17:00:00",
            "operatingzone": "STEVENAGE",
        }
    ]
    ok_result = UKPNApiResult(success=True, records=mock_records, total_count=1)
    with patch.object(UKPNApiClient, "fetch_all_incidents", return_value=ok_result):
        rc = run_monitoring_cycle(cfg)

    assert rc == 0
    backups = list((tmp_path / "backups").glob("*.xlsx"))
    assert len(backups) == 1

    wb = openpyxl.load_workbook(wb_path, data_only=False)
    for sheet in (
        "References",
        "Siteinfo",
        "Bulk SiteFinder",
        "Spectrum",
        "MWLinks",
        "ML IP",
        "EELTE_QOS",
        "EE Apollo",
        "H3G Chariot",
        "UKPN Outages",
        "Outage History",
        "Monitoring Log",
    ):
        assert sheet in wb.sheetnames
    # Verify formulas were preserved intact
    assert wb["References"]["B3"].value == "=COUNTA(Siteinfo!C4:C11)"
    assert wb["Spectrum"]["B2"].value == "=1+1"
    wb.close()


def test_12_consecutive_cycles_no_duplicates(tmp_path: Path):
    """TEST 12: Two consecutive cycles produce no duplicate incidents or history rows."""
    wb_path = create_sample_workbook(tmp_path / "sample.xlsx")
    cfg = load_config(Path(__file__).resolve().parent.parent / "config.json")
    cfg["workbook_path"] = str(wb_path)
    cfg["backup_dir"] = str(tmp_path / "backups")
    cfg["log_dir"] = str(tmp_path / "logs")
    cfg["lock_file"] = str(tmp_path / "test.lock")

    mock_records = [
        {
            "incidentreference": "INCD-TEST-12",
            "powercuttype": "Unplanned",
            "incidenttypename": "Unplanned",
            "statusid": 2,
            "creationdatetime": "2026-12-04T09:00:00",
            "postcodesaffected": "SG3 6",
            "fullpostcodedata": "SG36SA",
            "nocustomeraffected": 10,
            "estimatedrestorationdate": "2026-12-04T17:00:00",
            "operatingzone": "STEVENAGE",
        }
    ]
    ok_result = UKPNApiResult(success=True, records=mock_records, total_count=1)
    with patch.object(UKPNApiClient, "fetch_all_incidents", return_value=ok_result):
        assert run_monitoring_cycle(cfg) == 0
        wb1 = openpyxl.load_workbook(wb_path)
        hist_rows_after_1 = wb1["Outage History"].max_row
        wb1.close()

        assert run_monitoring_cycle(cfg) == 0
        wb2 = openpyxl.load_workbook(wb_path)
        hist_rows_after_2 = wb2["Outage History"].max_row
        outage_rows_after_2 = wb2["UKPN Outages"].max_row
        log_rows_after_2 = wb2["Monitoring Log"].max_row
        wb2.close()

    assert outage_rows_after_2 == 2  # header + 1 incident
    assert hist_rows_after_2 == hist_rows_after_1  # no duplicate history
    assert log_rows_after_2 == 3  # header + 2 execution logs
    existing = read_existing_outages(wb_path)
    assert list(existing.keys()) == ["INCD-TEST-12"]
