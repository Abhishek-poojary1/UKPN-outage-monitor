from __future__ import annotations

from dataclasses import dataclass, field

from src.history_manager import HistoryEntry, HistoryManager
from src.outage_processor import OutageRecord
from src.postcode_matcher import EXACT_MATCH, SiteOutageMatch, SiteRecord


@dataclass
class TrackedIncident:
    """Merged incident state stored in the UKPN Outages worksheet."""

    incident_id: str
    outage_type: str
    status: str  # Active | Restored | Missing from Feed
    description: str
    creation_date: str
    affected_postcodes: str
    full_postcodes: str
    customers_affected: int
    expected_restoration: str
    actual_restoration: str
    operating_zone: str
    matched_site_count: int
    matched_site_ids: str
    last_checked: str


@dataclass
class SiteStatusUpdate:
    """Computed outage summary to write back to a site row."""

    row_index: int
    site_id: str
    power_status: str
    incident_ids: str
    outage_type: str
    outage_start: str
    expected_restoration: str
    actual_restoration: str
    customers_affected: str
    last_checked: str
    match_type: str


@dataclass
class TrackingResult:
    """Output of a full incident tracking cycle."""

    incidents: list[TrackedIncident] = field(default_factory=list)
    site_updates: list[SiteStatusUpdate] = field(default_factory=list)
    history_entries: list[HistoryEntry] = field(default_factory=list)
    new_incidents_count: int = 0
    updated_incidents_count: int = 0
    restored_incidents_count: int = 0
    missing_incidents_count: int = 0
    matched_sites_count: int = 0


def _pick_site_power_status(active_types: list[str], has_restored: bool, has_missing: bool) -> str:
    lowered = {t.lower() for t in active_types}
    if "unplanned" in lowered:
        return "Unplanned Outage"
    if "planned" in lowered:
        return "Planned Outage"
    if active_types:
        return "Unplanned Outage"
    if has_missing:
        return "Data Unavailable / Unknown"
    if has_restored:
        return "Restored"
    return "Normal"


def track_incidents(
    previous_incidents: dict[str, TrackedIncident],
    current_outages: list[OutageRecord],
    sites: list[SiteRecord],
    matches: list[SiteOutageMatch],
    check_timestamp: str,
) -> TrackingResult:
    """Reconcile current UKPN outages with previous state and compute site statuses."""
    history = HistoryManager(check_timestamp)
    result = TrackingResult()

    matches_by_incident: dict[str, list[SiteOutageMatch]] = {}
    matches_by_site: dict[str, list[SiteOutageMatch]] = {}
    for m in matches:
        matches_by_incident.setdefault(m.incident_id, []).append(m)
        matches_by_site.setdefault(m.site_id, []).append(m)

    current_by_id = {o.incident_id: o for o in current_outages}
    merged_by_id: dict[str, TrackedIncident] = {}

    # 1. Process all incidents present in the latest API response
    for inc_id, outage in current_by_id.items():
        inc_matches = matches_by_incident.get(inc_id, [])
        matched_ids = sorted({m.site_id for m in inc_matches})
        matched_ids_str = ", ".join(matched_ids)
        exp_rest = outage.expected_restoration or ""
        act_rest = outage.actual_restoration or ""
        creation = outage.creation_date or ""

        prev = previous_incidents.get(inc_id)
        if prev is None:
            # NEW INCIDENT
            result.new_incidents_count += 1
            if outage.is_restored:
                result.restored_incidents_count += 1
            history.record(
                incident_id=inc_id,
                previous_status="None",
                new_status=outage.status,
                outage_type=outage.outage_type,
                expected_restoration=exp_rest,
                change_description=f"New {outage.outage_type} incident detected ({outage.status})",
            )
            for m in inc_matches:
                history.record(
                    incident_id=inc_id,
                    previous_status="Normal",
                    new_status=outage.status,
                    outage_type=outage.outage_type,
                    site_id=m.site_id,
                    site_postcode=m.site_postcode,
                    expected_restoration=exp_rest,
                    match_type=m.match_type,
                    change_description=f"Site match discovered ({m.match_type})",
                )
        else:
            # EXISTING INCIDENT
            changes: list[str] = []
            if prev.status != outage.status:
                changes.append(f"Status changed {prev.status} -> {outage.status}")
                if outage.status == "Restored":
                    result.restored_incidents_count += 1
            if prev.expected_restoration != exp_rest:
                changes.append(
                    f"Expected restoration changed '{prev.expected_restoration}' -> '{exp_rest}'"
                )
            if prev.actual_restoration != act_rest and act_rest:
                changes.append(f"Actual restoration recorded: {act_rest}")
            if prev.customers_affected != outage.customers_affected:
                changes.append(
                    f"Customers affected changed {prev.customers_affected} -> {outage.customers_affected}"
                )

            prev_site_set = {s.strip() for s in prev.matched_site_ids.split(",") if s.strip()}
            new_site_set = set(matched_ids)
            newly_matched = new_site_set - prev_site_set
            for m in inc_matches:
                if m.site_id in newly_matched:
                    history.record(
                        incident_id=inc_id,
                        previous_status="Normal",
                        new_status=outage.status,
                        outage_type=outage.outage_type,
                        site_id=m.site_id,
                        site_postcode=m.site_postcode,
                        expected_restoration=exp_rest,
                        match_type=m.match_type,
                        change_description=f"New site match discovered ({m.match_type})",
                    )

            if changes:
                result.updated_incidents_count += 1
                history.record(
                    incident_id=inc_id,
                    previous_status=prev.status,
                    new_status=outage.status,
                    outage_type=outage.outage_type,
                    site_id=matched_ids_str,
                    expected_restoration=exp_rest,
                    change_description="; ".join(changes),
                )

        merged_by_id[inc_id] = TrackedIncident(
            incident_id=inc_id,
            outage_type=outage.outage_type,
            status=outage.status,
            description=outage.description,
            creation_date=creation,
            affected_postcodes=outage.affected_postcodes_raw,
            full_postcodes=outage.full_postcodes_raw,
            customers_affected=outage.customers_affected,
            expected_restoration=exp_rest,
            actual_restoration=act_rest,
            operating_zone=outage.operating_zone,
            matched_site_count=len(matched_ids),
            matched_site_ids=matched_ids_str,
            last_checked=check_timestamp,
        )

    # 2. Handle incidents that disappeared from the latest API response
    for inc_id, prev in previous_incidents.items():
        if inc_id in current_by_id:
            continue

        # Never automatically mark a missing incident as Restored
        if prev.status == "Active":
            new_status = "Missing from Feed"
            result.missing_incidents_count += 1
            history.record(
                incident_id=inc_id,
                previous_status=prev.status,
                new_status=new_status,
                outage_type=prev.outage_type,
                site_id=prev.matched_site_ids,
                expected_restoration=prev.expected_restoration,
                change_description=(
                    "Incident disappeared from UKPN API feed; not marked Restored "
                    "(last known state retained for investigation)"
                ),
            )
        else:
            new_status = prev.status

        merged_by_id[inc_id] = TrackedIncident(
            incident_id=prev.incident_id,
            outage_type=prev.outage_type,
            status=new_status,
            description=prev.description,
            creation_date=prev.creation_date,
            affected_postcodes=prev.affected_postcodes,
            full_postcodes=prev.full_postcodes,
            customers_affected=prev.customers_affected,
            expected_restoration=prev.expected_restoration,
            actual_restoration=prev.actual_restoration,
            operating_zone=prev.operating_zone,
            matched_site_count=prev.matched_site_count,
            matched_site_ids=prev.matched_site_ids,
            last_checked=prev.last_checked,
        )

    # 3. Compute per-site status considering all incidents affecting each site
    for site in sites:
        site_matches = matches_by_site.get(site.site_id, [])
        # Also include any missing-from-feed incidents that previously matched this site
        matched_inc_ids = {m.incident_id for m in site_matches}
        for inc_id, tracked in merged_by_id.items():
            if inc_id not in matched_inc_ids and tracked.status == "Missing from Feed":
                prev_ids = {s.strip() for s in tracked.matched_site_ids.split(",") if s.strip()}
                if site.site_id in prev_ids:
                    matched_inc_ids.add(inc_id)

        if not matched_inc_ids:
            result.site_updates.append(
                SiteStatusUpdate(
                    row_index=site.row_index,
                    site_id=site.site_id,
                    power_status="Normal",
                    incident_ids="",
                    outage_type="",
                    outage_start="",
                    expected_restoration="",
                    actual_restoration="",
                    customers_affected="",
                    last_checked=check_timestamp,
                    match_type="",
                )
            )
            continue

        result.matched_sites_count += 1
        relevant_tracked = [
            merged_by_id[iid] for iid in sorted(matched_inc_ids) if iid in merged_by_id
        ]
        active_incs = [t for t in relevant_tracked if t.status == "Active"]
        restored_incs = [t for t in relevant_tracked if t.status == "Restored"]
        missing_incs = [t for t in relevant_tracked if t.status == "Missing from Feed"]

        power_status = _pick_site_power_status(
            [t.outage_type for t in active_incs],
            has_restored=bool(restored_incs),
            has_missing=bool(missing_incs),
        )

        # Prefer active incidents for primary display, else restored/missing
        display_incs = active_incs or missing_incs or restored_incs
        inc_ids_str = "; ".join(t.incident_id for t in display_incs)
        types_str = "; ".join(sorted({t.outage_type for t in display_incs if t.outage_type}))
        starts_str = "; ".join(t.creation_date for t in display_incs if t.creation_date)
        exp_str = "; ".join(t.expected_restoration for t in display_incs if t.expected_restoration)
        act_str = "; ".join(t.actual_restoration for t in display_incs if t.actual_restoration)
        cust_total = sum(t.customers_affected for t in display_incs)

        match_types = {m.match_type for m in site_matches if m.incident_id in {t.incident_id for t in display_incs}}
        if EXACT_MATCH in match_types:
            match_type_str = EXACT_MATCH
        elif match_types:
            match_type_str = "; ".join(sorted(match_types))
        else:
            match_type_str = "Previous Match (Missing from Feed)"

        result.site_updates.append(
            SiteStatusUpdate(
                row_index=site.row_index,
                site_id=site.site_id,
                power_status=power_status,
                incident_ids=inc_ids_str,
                outage_type=types_str,
                outage_start=starts_str,
                expected_restoration=exp_str,
                actual_restoration=act_str,
                customers_affected=str(cust_total) if display_incs else "",
                last_checked=check_timestamp,
                match_type=match_type_str,
            )
        )

    result.incidents = sorted(merged_by_id.values(), key=lambda x: x.incident_id)
    result.history_entries = history.entries
    return result
