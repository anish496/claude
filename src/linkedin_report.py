"""
LinkedIn Campaign Manager CSV parser.

LinkedIn's CSV export can start with several metadata rows before the actual
table header.  This module finds the header row automatically, locates the
spend column by keyword matching, and returns aggregated spend metrics.

Typical exported CSV columns (names vary by export settings):
    Campaign name, Start date, End date, Impressions, Clicks,
    Average CTR, Conversions, Cost per conversion, Spend / Amount Spent
"""
from __future__ import annotations

import io
import logging
import os
import re
from pathlib import Path
from typing import Optional, Union

import pandas as pd

logger = logging.getLogger(__name__)

# Keywords used to identify the "spend" column (case-insensitive substring match)
_SPEND_KEYWORDS = [
    "spend",
    "cost",
    "amount spent",
    "total spend",
    "budget spent",
    "total cost",
]

# Keywords that indicate a row is a grand-total / summary row added by LinkedIn
_TOTAL_ROW_KEYWORDS = ["total", "grand total"]


def _find_spend_column(columns: list[str]) -> Optional[str]:
    for col in columns:
        if any(kw in col.lower() for kw in _SPEND_KEYWORDS):
            return col
    return None


def _clean_currency(value: Union[str, float, int, None]) -> float:
    """Strip currency symbols / commas and return a float."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    # Remove everything except digits and the decimal point
    cleaned = re.sub(r"[^\d.]", "", str(value))
    return float(cleaned) if cleaned else 0.0


def _try_parse(raw: Union[str, bytes], skip_rows: int) -> Optional[pd.DataFrame]:
    """Attempt to parse the raw CSV content, skipping `skip_rows` header rows."""
    try:
        if isinstance(raw, bytes):
            df = pd.read_csv(io.BytesIO(raw), skiprows=skip_rows, dtype=str)
        else:
            df = pd.read_csv(raw, skiprows=skip_rows, dtype=str)
        if _find_spend_column(list(df.columns)):
            return df
    except Exception:
        pass
    return None


def parse_linkedin_csv(source: Union[str, Path, bytes]) -> dict:
    """
    Parse a LinkedIn Campaign Manager CSV export.

    Args:
        source: File path string/Path, or raw bytes content of the CSV.

    Returns:
        dict with keys:
            total_spend (float)   – Sum of all spend values in the file.
            row_count   (int)     – Number of data rows (excluding totals).
            spend_column (str)    – Name of the detected spend column.
            date_range  (str)     – "start → end" dates if detectable, else "".
            error       (str)     – Non-empty if something went wrong.
    """
    result: dict = {
        "total_spend": 0.0,
        "row_count": 0,
        "spend_column": "",
        "date_range": "",
        "error": "",
    }

    # Validate file exists when a path is given
    if isinstance(source, (str, Path)) and not os.path.exists(source):
        result["error"] = f"CSV file not found: {source}"
        logger.error(result["error"])
        return result

    # Try skipping 0..4 metadata rows to find the actual header
    df: Optional[pd.DataFrame] = None
    for skip in range(5):
        df = _try_parse(source, skip_rows=skip)
        if df is not None:
            logger.debug("LinkedIn CSV parsed successfully with skip_rows=%d", skip)
            break

    if df is None:
        result["error"] = "Could not locate a spend column in the CSV. Check the file format."
        logger.error(result["error"])
        return result

    spend_col = _find_spend_column(list(df.columns))
    result["spend_column"] = spend_col  # type: ignore[assignment]

    # Drop LinkedIn-generated "Total" summary rows
    if "Campaign name" in df.columns or "campaign name" in df.columns:
        name_col = next(c for c in df.columns if "campaign" in c.lower() and "name" in c.lower())
        mask = df[name_col].fillna("").str.lower().isin(_TOTAL_ROW_KEYWORDS)
        df = df[~mask]

    result["row_count"] = len(df)

    # Sum spend column
    total = 0.0
    for raw_val in df[spend_col].dropna():  # type: ignore[index]
        total += _clean_currency(raw_val)
    result["total_spend"] = total

    # Try to extract date range from Start date / End date columns
    for start_kw, end_kw in [("start date", "end date"), ("start", "end")]:
        start_col = next((c for c in df.columns if start_kw in c.lower()), None)
        end_col = next((c for c in df.columns if end_kw in c.lower() and c != start_col), None)
        if start_col and end_col:
            try:
                start = df[start_col].dropna().min()
                end = df[end_col].dropna().max()
                result["date_range"] = f"{start} → {end}"
            except Exception:
                pass
            break

    logger.info(
        "LinkedIn CSV: %d rows, spend column '%s', total=$%.2f",
        result["row_count"],
        result["spend_column"],
        result["total_spend"],
    )
    return result
