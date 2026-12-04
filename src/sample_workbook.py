from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill


def create_sample_workbook(output_path: str | Path) -> Path:
    """Create a clearly labelled SAMPLE Excel workbook using dummy data and the video's structure."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    # Default sheet -> References
    ws_ref = wb.active
    ws_ref.title = "References"
    ws_ref["A1"] = "SAMPLE WORKBOOK - DUMMY DATA ONLY (NOT REAL NETWORK SITES)"
    ws_ref["A1"].font = Font(bold=True, color="9C0006")
    ws_ref["A3"] = "Total Sample Sites"
    ws_ref["B3"] = '=COUNTA(Siteinfo!C4:C11)'
    ws_ref["A4"] = "Valid Postcodes Note"
    ws_ref["B4"] = "Includes intentionally blank/invalid postcode rows for validation testing"

    # Siteinfo sheet (headers on row 3 to verify non-row-1 header detection)
    ws_site = wb.create_sheet(title="Siteinfo")
    ws_site["A1"] = "SAMPLE SITEINFO WORKBOOK - DUMMY DATA FOR TESTING ONLY"
    ws_site["A1"].font = Font(bold=True, color="9C0006")
    ws_site["A2"] = "Generated from video structure reference"

    headers = [
        "Cell ID",
        "MBNL Site ID",
        "Site ID",
        "Common Site ID",
        "SA3",
        "SA4",
        "HardySvcArea",
        "Site Type - Site Name",
        "Locality, City, County",
        "Site_Postcode",
        "Latitude",
        "Longitude",
        "Tech",
        "Hub",
        "RAN Vendor",
        "Transmission Supplier",
        "Transmission Solution",
        "RAN IP",
    ]
    header_fill = PatternFill(start_color="305496", end_color="305496", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    for col_idx, h in enumerate(headers, start=1):
        cell = ws_site.cell(row=3, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font

    # Dummy site records (some match UKPN regions, plus 1 blank & 1 invalid postcode)
    dummy_rows = [
        [20052, "DUMMY_EHE028", "DUMMY_1502041", "DUMMY_1502041", "UK_SA3", "UK_SA401", "3, South East - North", "RT - SAMPLE WATER TOWER", "DATCHWORTH, HERTFORDSHIRE", "SG3 6SA", 51.849052, -0.156619, "EE_LTE", 91693, "VendorA", "SupplierX", "IPVPN", "10.0.0.1"],
        [20053, "DUMMY_SE1901", "DUMMY_1502042", "DUMMY_1502042", "UK_SA3", "UK_SA402", "2, London - South", "GF - SAMPLE CROYDON HUB", "CROYDON, LONDON", "SE19 3HG", 51.41551, -0.09377, "EE_LTE", 91694, "VendorA", "SupplierX", "IPVPN", "10.0.0.2"],
        [20054, "DUMMY_SE1902", "DUMMY_1502043", "DUMMY_1502043", "UK_SA3", "UK_SA402", "2, London - South", "RT - SAMPLE NORWOOD", "NORWOOD, LONDON", "SE19 3ZZ", 51.41600, -0.09400, "H3G_LTE", 901478, "VendorB", "SupplierY", "IPVPN", "10.0.0.3"],
        [20055, "DUMMY_TN3101", "DUMMY_1502044", "DUMMY_1502044", "UK_SA3", "UK_SA403", "3, South East - East", "RT - SAMPLE RYE MAST", "RYE, EAST SUSSEX", "TN31 6TW", 50.96515, 0.63359, "EE_LTE", 91695, "VendorA", "SupplierX", "IPVPN", "10.0.0.4"],
        [20056, "DUMMY_CM9801", "DUMMY_1502045", "DUMMY_1502045", "UK_SA3", "UK_SA404", "1, Eastern - Essex", "GF - SAMPLE MALDON", "MALDON, ESSEX", "CM9 8LW", 51.73000, 0.67500, "EE_LTE", 91696, "VendorA", "SupplierX", "IPVPN", "10.0.0.5"],
        [20057, "DUMMY_IG7601", "DUMMY_1502046", "DUMMY_1502046", "UK_SA3", "UK_SA405", "1, Eastern - North East", "RT - SAMPLE CHIGWELL", "CHIGWELL, ESSEX", "IG7 6AH", 51.63298, 0.11395, "H3G_LTE", 901479, "VendorB", "SupplierY", "IPVPN", "10.0.0.6"],
        [20058, "DUMMY_BLANK1", "DUMMY_1502047", "DUMMY_1502047", "UK_SA3", "UK_SA406", "1, Eastern", "GF - SAMPLE BLANK PC", "TEST, ESSEX", "", 51.50000, 0.10000, "EE_LTE", 91697, "VendorA", "SupplierX", "IPVPN", "10.0.0.7"],
        [20059, "DUMMY_INVLD1", "DUMMY_1502048", "DUMMY_1502048", "UK_SA3", "UK_SA406", "1, Eastern", "GF - SAMPLE INVALID PC", "TEST, ESSEX", "INVALID_PC", 51.51000, 0.11000, "EE_LTE", 91698, "VendorA", "SupplierX", "IPVPN", "10.0.0.8"],
    ]
    for r_offset, row_data in enumerate(dummy_rows, start=4):
        for c_idx, val in enumerate(row_data, start=1):
            ws_site.cell(row=r_offset, column=c_idx, value=val)

    # Create the remaining sheets visible in the video to verify preservation
    for extra_sheet in (
        "Bulk SiteFinder",
        "Spectrum",
        "MWLinks",
        "ML IP",
        "EELTE_QOS",
        "EE Apollo",
        "H3G Chariot",
    ):
        ws_extra = wb.create_sheet(title=extra_sheet)
        ws_extra["A1"] = f"SAMPLE {extra_sheet} - Placeholder Sheet (Preserved by Monitor)"
        ws_extra["A2"] = "Formula Check"
        ws_extra["B2"] = "=1+1"

    wb.save(path)
    return path


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent.parent / "data" / "SAMPLE_SiteInfo_Workbook.xlsx"
    created = create_sample_workbook(dest)
    print(f"Created sample workbook at: {created}")
