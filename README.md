# UKPN Network Site Power Outage Monitoring System

Cross-platform (macOS & Windows) local automation that monitors UK Power Networks (`ukpn-live-faults`) across Eastern, London, and South Eastern Power Networks, matches outages against network site postcodes (exact full-postcode and postcode-sector levels), and safely updates your Excel workbook every 15 minutes.

## Official Data Source & Limitations

- **API:** `https://ukpowernetworks.opendatasoft.com/api/explore/v2.1/catalog/datasets/ukpn-live-faults/records`
- **Known Limitations:** UKPN Live Faults is a near real-time ADMS/PowerOn feed and may be partially complete. Per UKPN's methodology, faults affecting 5 or fewer customers that cannot be aggregated are omitted.

---

## Setup (macOS / Linux)

```bash
cd /Users/fci/Desktop/ukpn-outage-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Setup (Windows PowerShell)

```powershell
cd C:\path\to\ukpn-outage-monitor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## Connecting Your Real Workbook

Edit `config.json`:
- `workbook_path`: Path to your real `.xlsx` workbook.
- `site_sheet_name`: Worksheet containing your tabular site list (e.g. `Siteinfo` or `Bulk SiteFinder`).
- `postcode_column`: Exact postcode column header (e.g. `Site_Postcode`).
- `header_row`: `null` for auto-detection, or an integer row number.

## Manual Commands

```bash
# Inspect workbook structure (macOS)
.venv/bin/python main.py --inspect

# Run a single monitoring check (macOS)
.venv/bin/python main.py --once

# Run the 12-test validation suite (macOS)
.venv/bin/pytest -v
```

On Windows, replace `.venv/bin/python` with `.venv\Scripts\python.exe` and `.venv/bin/pytest` with `.venv\Scripts\pytest.exe`.

---

## Automatic 15-Minute Scheduling

### macOS (`launchd`)

- **Install & Start:**
  ```bash
  cp launchd/com.local.ukpn-outage-monitor.plist ~/Library/LaunchAgents/
  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.local.ukpn-outage-monitor.plist
  ```
- **Check Status:**
  ```bash
  launchctl list | grep com.local.ukpn-outage-monitor
  ```
- **Stop / Uninstall:**
  ```bash
  launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.local.ukpn-outage-monitor.plist
  rm -f ~/Library/LaunchAgents/com.local.ukpn-outage-monitor.plist
  ```

### Windows (Task Scheduler)

Run in PowerShell (adjusting `C:\path\to\ukpn-outage-monitor` to your folder):

```powershell
schtasks /Create /TN "UKPN Outage Monitor" /SC MINUTE /MO 15 /TR "\"C:\path\to\ukpn-outage-monitor\.venv\Scripts\python.exe\" \"C:\path\to\ukpn-outage-monitor\main.py\" --once" /F
```

- **Run immediately:** `schtasks /Run /TN "UKPN Outage Monitor"`
- **Check status:** `schtasks /Query /TN "UKPN Outage Monitor" /V /FO LIST`
- **Delete task:** `schtasks /Delete /TN "UKPN Outage Monitor" /F`
# UKPN-outage-monitor
