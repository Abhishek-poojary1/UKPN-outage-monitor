from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import requests

DEFAULT_BASE_URL = (
    "https://ukpowernetworks.opendatasoft.com/api/explore/v2.1/"
    "catalog/datasets/ukpn-live-faults/records"
)

SOURCE_LIMITATIONS = (
    "UKPN Live Faults (ADMS/PowerOn) is near real-time and may be partially complete. "
    "Faults affecting 5 or fewer customers that cannot be aggregated are omitted by UKPN."
)


@dataclass
class UKPNApiResult:
    """Container for a complete UKPN Live Faults API fetch."""

    success: bool
    records: list[dict[str, Any]] = field(default_factory=list)
    total_count: int = 0
    api_status: str = "OK"
    http_status: int | None = None
    error: str | None = None
    source_limitations: str = SOURCE_LIMITATIONS


class UKPNApiClient:
    """Client for the official UK Power Networks Live Faults Open Data API."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        page_limit: int = 100,
        timeout_seconds: float = 20.0,
        retry_count: int = 3,
        retry_backoff_seconds: float = 2.0,
        session: requests.Session | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.base_url = base_url
        self.page_limit = max(1, min(int(page_limit), 100))
        self.timeout_seconds = float(timeout_seconds)
        self.retry_count = max(1, int(retry_count))
        self.retry_backoff_seconds = float(retry_backoff_seconds)
        self.session = session or requests.Session()
        self.logger = logger or logging.getLogger("ukpn_monitor.api")

    def _request_page(self, offset: int) -> tuple[dict[str, Any], int]:
        """Fetch a single paginated page with exponential backoff retries."""
        params = {"limit": self.page_limit, "offset": offset}
        last_exc: Exception | None = None

        for attempt in range(1, self.retry_count + 1):
            try:
                response = self.session.get(
                    self.base_url,
                    params=params,
                    timeout=self.timeout_seconds,
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("results"), list
                ):
                    raise ValueError(
                        "Invalid UKPN API JSON schema: expected dict with 'results' list"
                    )
                return payload, response.status_code
            except (requests.RequestException, ValueError) as exc:
                last_exc = exc
                self.logger.warning(
                    "UKPN API request failed (offset=%s, attempt=%s/%s): %s",
                    offset,
                    attempt,
                    self.retry_count,
                    exc,
                )
                if attempt < self.retry_count:
                    sleep_time = self.retry_backoff_seconds * (2 ** (attempt - 1))
                    time.sleep(sleep_time)

        raise RuntimeError(f"UKPN API failed after {self.retry_count} attempts: {last_exc}")

    def fetch_all_incidents(self) -> UKPNApiResult:
        """Fetch all paginated records from the UKPN Live Faults dataset."""
        all_records: list[dict[str, Any]] = []
        offset = 0
        total_count = 0
        last_http_status: int | None = None

        try:
            while True:
                payload, status_code = self._request_page(offset)
                last_http_status = status_code
                total_count = int(payload.get("total_count", 0) or 0)
                batch = payload.get("results", [])
                all_records.extend(batch)

                if not batch or len(all_records) >= total_count:
                    break
                offset += len(batch)

            self.logger.info(
                "Fetched %d/%d records from UKPN Live Faults API",
                len(all_records),
                total_count,
            )
            return UKPNApiResult(
                success=True,
                records=all_records,
                total_count=total_count,
                api_status=f"OK (HTTP {last_http_status})",
                http_status=last_http_status,
            )
        except Exception as exc:
            self.logger.error("Failed to fetch UKPN Live Faults: %s", exc)
            return UKPNApiResult(
                success=False,
                records=[],
                total_count=0,
                api_status="ERROR",
                http_status=last_http_status,
                error=str(exc),
            )
