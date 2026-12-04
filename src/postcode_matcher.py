from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.outage_processor import OutageRecord

# Standard UK postcode regex (case-insensitive, optional internal space)
_UK_FULL_POSTCODE_RE = re.compile(
    r"^([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})$"
)
# UK postcode sector regex: outward code + space + single digit (e.g. "SG3 6", "EC1A 1")
_UK_SECTOR_RE = re.compile(r"^([A-Z]{1,2}\d[A-Z\d]?)\s*(\d)$")

EXACT_MATCH = "Exact Full Postcode"
SECTOR_MATCH = "Postcode Sector"


@dataclass
class SiteRecord:
    """Normalized representation of a network site row from Excel."""

    row_index: int
    site_id: str
    raw_postcode: str
    normalized_postcode: str | None
    postcode_sector: str | None
    site_name: str = ""
    extra: dict[str, object] | None = None


@dataclass
class SiteOutageMatch:
    """Represents a match between an OutageRecord and a SiteRecord."""

    incident_id: str
    site_id: str
    row_index: int
    site_postcode: str
    match_type: str  # EXACT_MATCH or SECTOR_MATCH


def normalize_postcode(value: object) -> str | None:
    """Normalize a full UK postcode to uppercase 'OUTWARD INWARD' or return None."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", "", str(value).strip().upper())
    if not cleaned:
        return None
    match = _UK_FULL_POSTCODE_RE.match(cleaned)
    if not match:
        return None
    return f"{match.group(1)} {match.group(2)}"


def extract_postcode_sector(normalized_postcode: str | None) -> str | None:
    """Extract the postcode sector (e.g. 'SG3 6') from a normalized full postcode."""
    if not normalized_postcode:
        return None
    parts = normalized_postcode.split(" ")
    if len(parts) != 2 or not parts[1]:
        return None
    return f"{parts[0]} {parts[1][0]}"


def normalize_postcode_sector(value: object) -> str | None:
    """Normalize a UK postcode sector (or full postcode) to 'OUTWARD N'."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", "", str(value).strip().upper())
    if not cleaned:
        return None
    full_match = _UK_FULL_POSTCODE_RE.match(cleaned)
    if full_match:
        return f"{full_match.group(1)} {full_match.group(2)[0]}"
    sector_match = _UK_SECTOR_RE.match(cleaned)
    if sector_match:
        return f"{sector_match.group(1)} {sector_match.group(2)}"
    return None


def match_outages_to_sites(
    sites: list[SiteRecord],
    outages: list[OutageRecord],
) -> list[SiteOutageMatch]:
    """Match UKPN outages against network sites using 2-level postcode matching.

    Level 1: Exact full postcode match.
    Level 2: Postcode sector match (only when Level 1 does not match).
    Supports one outage matching multiple sites and one site matching multiple outages.
    """
    matches: list[SiteOutageMatch] = []

    for outage in outages:
        full_set = set(outage.full_postcodes)
        sector_set = set(outage.affected_sectors)

        for site in sites:
            if not site.normalized_postcode:
                continue

            if site.normalized_postcode in full_set:
                matches.append(
                    SiteOutageMatch(
                        incident_id=outage.incident_id,
                        site_id=site.site_id,
                        row_index=site.row_index,
                        site_postcode=site.normalized_postcode,
                        match_type=EXACT_MATCH,
                    )
                )
            elif site.postcode_sector and site.postcode_sector in sector_set:
                matches.append(
                    SiteOutageMatch(
                        incident_id=outage.incident_id,
                        site_id=site.site_id,
                        row_index=site.row_index,
                        site_postcode=site.normalized_postcode,
                        match_type=SECTOR_MATCH,
                    )
                )

    return matches
