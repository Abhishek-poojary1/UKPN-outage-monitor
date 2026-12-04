from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.postcode_matcher import normalize_postcode, normalize_postcode_sector


@dataclass
class OutageRecord:
    """Normalized representation of a UKPN Live Faults incident."""

    incident_id: str
    outage_type: str  # Planned | Unplanned | Multiple | Unknown
    status: str  # Active | Restored | Cluster
    description: str
    creation_date: str | None
    affected_postcodes_raw: str
    full_postcodes_raw: str
    affected_sectors: list[str] = field(default_factory=list)
    full_postcodes: list[str] = field(default_factory=list)
    customers_affected: int = 0
    expected_restoration: str | None = None
    actual_restoration: str | None = None
    operating_zone: str = ""
    latitude: float | None = None
    longitude: float | None = None
    is_cluster: bool = False
    is_restored: bool = False


def _clean_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.startswith("0001-01-01"):
        return None
    return text


def _split_semicolon(value: Any) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in str(value).split(";") if part.strip()]


def normalize_ukpn_record(raw: dict[str, Any]) -> OutageRecord | None:
    """Convert a raw UKPN API record into an OutageRecord."""
    incident_id = str(raw.get("incidentreference") or "").strip()
    if not incident_id:
        return None

    powercut_type = str(raw.get("powercuttype") or "").strip()
    incident_type_name = str(raw.get("incidenttypename") or "").strip()
    status_id = raw.get("statusid")
    actual_restoration = _clean_timestamp(raw.get("restoreddatetime"))

    is_cluster = powercut_type.lower() == "multiple" or incident_id.startswith("MULT-")
    is_restored = (
        powercut_type.lower() == "restored"
        or incident_type_name.lower() == "restored"
        or status_id == 5
        or actual_restoration is not None
    )

    if is_cluster:
        outage_type = "Multiple"
        status = "Cluster"
    elif is_restored:
        # Preserve Planned vs Unplanned if planneddate is present, else Unplanned/Restored
        if raw.get("planneddate"):
            outage_type = "Planned"
        elif incident_type_name and incident_type_name.lower() != "restored":
            outage_type = incident_type_name
        else:
            outage_type = "Unplanned"
        status = "Restored"
    else:
        raw_type = powercut_type or incident_type_name or "Unknown"
        if raw_type.lower() in {"planned", "unplanned"}:
            outage_type = raw_type.capitalize()
        else:
            outage_type = raw_type
        status = "Active"

    # Description: prefer customer-friendly description, fallback to mainmessage/incidentdescription
    description = (
        raw.get("incidentcategorycustomerfriendlydescription")
        or raw.get("incidentdescription")
        or raw.get("mainmessage")
        or raw.get("plannedincidentreason")
        or ""
    )
    description = " ".join(str(description).split())

    raw_sectors = _split_semicolon(raw.get("postcodesaffected"))
    raw_full = _split_semicolon(raw.get("fullpostcodedata"))

    sectors = []
    for item in raw_sectors:
        sec = normalize_postcode_sector(item)
        if sec and sec not in sectors:
            sectors.append(sec)

    full_pcs = []
    for item in raw_full:
        pc = normalize_postcode(item)
        if pc and pc not in full_pcs:
            full_pcs.append(pc)

    cust = raw.get("nocustomeraffected")
    if cust is None or cust == 0:
        cust = raw.get("noplannedcustomers") or 0
    try:
        customers_affected = int(cust)
    except (TypeError, ValueError):
        customers_affected = 0

    geopoint = raw.get("geopoint") if isinstance(raw.get("geopoint"), dict) else {}
    lat = geopoint.get("lat")
    lon = geopoint.get("lon")

    return OutageRecord(
        incident_id=incident_id,
        outage_type=outage_type,
        status=status,
        description=description,
        creation_date=_clean_timestamp(raw.get("creationdatetime")),
        affected_postcodes_raw=";".join(raw_sectors),
        full_postcodes_raw=";".join(raw_full),
        affected_sectors=sectors,
        full_postcodes=full_pcs,
        customers_affected=customers_affected,
        expected_restoration=_clean_timestamp(raw.get("estimatedrestorationdate")),
        actual_restoration=actual_restoration,
        operating_zone=str(raw.get("operatingzone") or "").strip(),
        latitude=float(lat) if lat is not None else None,
        longitude=float(lon) if lon is not None else None,
        is_cluster=is_cluster,
        is_restored=is_restored,
    )


def process_outages(
    raw_records: list[dict[str, Any]], include_clusters: bool = False
) -> tuple[list[OutageRecord], dict[str, int]]:
    """Normalize raw API records and compute summary metrics."""
    incidents: list[OutageRecord] = []
    stats = {
        "total_raw": len(raw_records),
        "total_incidents": 0,
        "planned_active": 0,
        "unplanned_active": 0,
        "active_incidents": 0,
        "restored_incidents": 0,
        "cluster_records_skipped": 0,
    }

    for raw in raw_records:
        rec = normalize_ukpn_record(raw)
        if rec is None:
            continue
        if rec.is_cluster and not include_clusters:
            stats["cluster_records_skipped"] += 1
            continue
        incidents.append(rec)
        stats["total_incidents"] += 1
        if rec.is_restored:
            stats["restored_incidents"] += 1
        elif not rec.is_cluster:
            stats["active_incidents"] += 1
            if rec.outage_type.lower() == "planned":
                stats["planned_active"] += 1
            elif rec.outage_type.lower() == "unplanned":
                stats["unplanned_active"] += 1

    return incidents, stats
