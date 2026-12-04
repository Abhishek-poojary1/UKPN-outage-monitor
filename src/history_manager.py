from __future__ import annotations

from dataclasses import dataclass


@dataclass
class HistoryEntry:
    """Single change-log entry for the Outage History worksheet."""

    detection_timestamp: str
    incident_id: str
    site_id: str
    site_postcode: str
    previous_status: str
    new_status: str
    outage_type: str
    expected_restoration: str
    match_type: str
    change_description: str


class HistoryManager:
    """Builds deduplicated Outage History entries for meaningful state changes."""

    def __init__(self, timestamp: str) -> None:
        self.timestamp = timestamp
        self.entries: list[HistoryEntry] = []

    def record(
        self,
        incident_id: str,
        previous_status: str,
        new_status: str,
        outage_type: str,
        change_description: str,
        site_id: str = "",
        site_postcode: str = "",
        expected_restoration: str = "",
        match_type: str = "",
    ) -> None:
        self.entries.append(
            HistoryEntry(
                detection_timestamp=self.timestamp,
                incident_id=incident_id,
                site_id=site_id,
                site_postcode=site_postcode,
                previous_status=previous_status,
                new_status=new_status,
                outage_type=outage_type,
                expected_restoration=expected_restoration,
                match_type=match_type,
                change_description=change_description,
            )
        )
