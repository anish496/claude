"""
Attio API client for fetching deal pipeline data.

Fetches all deal records and groups them by stage to compute
S0, S1, and total pipeline counts and values.
"""
from __future__ import annotations

import os
import logging
import re
from typing import Optional

import requests

logger = logging.getLogger(__name__)

# How many records to request per page (Attio max is 500)
PAGE_SIZE = 500


class AttioClient:
    BASE_URL = "https://api.attio.com/v2"

    def __init__(
        self,
        api_key: str,
        deals_object_slug: str = "deals",
        stage_attribute_slug: str = "stage",
        value_attribute_slug: str = "value",
    ):
        self.deals_object_slug = deals_object_slug
        self.stage_attribute_slug = stage_attribute_slug
        self.value_attribute_slug = value_attribute_slug

        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _fetch_all_deals(self) -> list[dict]:
        """Return every deal record in the workspace, handling pagination."""
        all_records: list[dict] = []
        cursor: Optional[str] = None

        while True:
            payload: dict = {"limit": PAGE_SIZE}
            if cursor:
                payload["cursor"] = cursor

            url = f"{self.BASE_URL}/objects/{self.deals_object_slug}/records/query"
            try:
                resp = self._session.post(url, json=payload)
                resp.raise_for_status()
            except requests.HTTPError as exc:
                raise RuntimeError(
                    f"Attio API error {exc.response.status_code}: {exc.response.text}"
                ) from exc

            data = resp.json()
            records = data.get("data", [])
            all_records.extend(records)
            logger.debug("Fetched %d records (total so far: %d)", len(records), len(all_records))

            cursor = data.get("next_cursor")
            if not cursor:
                break

        return all_records

    def _get_stage_title(self, record: dict) -> str:
        """Return the stage title string from a deal record, or '' if missing."""
        values = record.get("values", {})
        stage_entries = values.get(self.stage_attribute_slug, [])
        if not stage_entries:
            return ""
        entry = stage_entries[0]
        # Status-type attribute
        status = entry.get("status", {})
        if status.get("title"):
            return status["title"]
        # Select-type attribute
        option = entry.get("option", {})
        if option.get("title"):
            return option["title"]
        # Plain text fallback
        return str(entry.get("value", ""))

    def _get_deal_value(self, record: dict) -> float:
        """Return the numeric monetary value of a deal, or 0.0."""
        values = record.get("values", {})
        # Try the configured value attribute first, then common alternatives
        for slug in [self.value_attribute_slug, "value", "deal_value", "amount", "arr", "acv"]:
            entries = values.get(slug, [])
            if entries:
                entry = entries[0]
                # Currency type
                cv = entry.get("currency_value")
                if cv is not None:
                    return float(cv)
                # Number type
                nv = entry.get("number_value")
                if nv is not None:
                    return float(nv)
        return 0.0

    @staticmethod
    def _is_pipeline_stage(stage: str) -> bool:
        """
        Return True if this stage counts toward the total pipeline.

        Pipeline rule: the stage name must start with a non-zero integer
        prefix in the format  "N. …"  (e.g. "1. Discovery (AE Qualified)",
        "2. Proposal", "3. Negotiation").

        Excluded automatically:
          • "0. SDR Qualified"  — starts with 0
          • "Lost"              — no numeric prefix
          • "AE DQ"             — no numeric prefix
          • Any other non-numbered stage
        """
        m = re.match(r"^(\d+)\.", stage.strip())
        return bool(m) and int(m.group(1)) >= 1

    def _get_deal_name(self, record: dict) -> str:
        values = record.get("values", {})
        for slug in ["name", "deal_name", "title"]:
            entries = values.get(slug, [])
            if entries:
                return str(entries[0].get("value", ""))
        return record.get("id", {}).get("record_id", "unknown")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_pipeline_summary(
        self,
        s0_stage: str,
        s1_stage: str,
    ) -> dict:
        """
        Fetch all deals and return a summary dict with keys:
            s0, s1, pipeline
        each containing:
            count       int
            total_value float
            deals       list of dicts with {name, value, stage}

        Args:
            s0_stage:  Stage title substring that identifies S0 deals
                       (e.g. "0. SDR Qualified").
            s1_stage:  Stage title substring that identifies S1 deals
                       (e.g. "1. Discovery (AE Qualified)").

        Pipeline definition:
            All deals whose stage name starts with a non-zero numeric prefix
            ("1. …", "2. …", etc.).  Stages like "0. SDR Qualified", "Lost",
            and "AE DQ" are excluded automatically.
        """
        all_deals = self._fetch_all_deals()
        logger.info("Total deals fetched from Attio: %d", len(all_deals))

        s0_deals: list[dict] = []
        s1_deals: list[dict] = []
        pipeline_deals: list[dict] = []

        for deal in all_deals:
            stage = self._get_stage_title(deal)
            stage_lower = stage.lower()
            value = self._get_deal_value(deal)
            name = self._get_deal_name(deal)
            deal_summary = {"name": name, "value": value, "stage": stage}

            if s0_stage.lower() in stage_lower:
                s0_deals.append(deal_summary)
            if s1_stage.lower() in stage_lower:
                s1_deals.append(deal_summary)

            # Pipeline = stages with numeric prefix >= 1
            if self._is_pipeline_stage(stage):
                pipeline_deals.append(deal_summary)

        def _summarize(deals: list[dict]) -> dict:
            total = sum(d["value"] for d in deals)
            return {"count": len(deals), "total_value": total, "deals": deals}

        return {
            "s0": _summarize(s0_deals),
            "s1": _summarize(s1_deals),
            "pipeline": _summarize(pipeline_deals),
        }


def client_from_env() -> AttioClient:
    api_key = os.environ["ATTIO_API_KEY"]
    return AttioClient(
        api_key=api_key,
        deals_object_slug=os.getenv("ATTIO_DEALS_OBJECT", "deals"),
        stage_attribute_slug=os.getenv("ATTIO_STAGE_ATTRIBUTE", "stage"),
        value_attribute_slug=os.getenv("ATTIO_VALUE_ATTRIBUTE", "value"),
    )
