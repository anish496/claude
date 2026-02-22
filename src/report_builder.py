"""
Builds Slack Block Kit payloads for the pipeline + spend report.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def _fmt_currency(value: float) -> str:
    """Format a float as a dollar amount (e.g. 1234567.5 → '$1,234,568')."""
    if value >= 1_000_000:
        return f"${value / 1_000_000:,.1f}M"
    if value >= 1_000:
        return f"${value / 1_000:,.0f}K"
    return f"${value:,.0f}"


def _stage_line(label: str, data: dict) -> str:
    count = data["count"]
    value = data["total_value"]
    deal_word = "deal" if count == 1 else "deals"
    return f"*{label}*: {count} {deal_word} — {_fmt_currency(value)}"


def build_report_blocks(
    attio_data: Optional[dict],
    linkedin_data: Optional[dict],
    s0_label: str = "S0",
    s1_label: str = "S1",
) -> list[dict]:
    """
    Build a Slack Block Kit block list for the pipeline report.

    Args:
        attio_data:    Output of AttioClient.get_pipeline_summary(), or None on error.
        linkedin_data: Output of parse_linkedin_csv(), or None if no CSV provided.
        s0_label:      Display label for the S0 stage (e.g. "S0 – Prospecting").
        s1_label:      Display label for the S1 stage (e.g. "S1 – Qualified").
    """
    now = datetime.now(tz=timezone.utc)
    date_str = now.strftime("%B %-d, %Y")  # e.g. "February 22, 2026"

    blocks: list[dict] = []

    # ── Header ──────────────────────────────────────────────────────────
    blocks.append(
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"Pipeline Report  —  {date_str}"},
        }
    )

    # ── Attio section ───────────────────────────────────────────────────
    if attio_data and "error" not in attio_data:
        s0 = attio_data["s0"]
        s1 = attio_data["s1"]
        pipeline = attio_data["pipeline"]

        attio_lines = [
            f"*:bar_chart: Attio Pipeline*",
            "",
            _stage_line(s0_label, s0),
            _stage_line(s1_label, s1),
            "",
            _stage_line(":file_folder: Total Pipeline", pipeline),
        ]
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(attio_lines)},
            }
        )
    elif attio_data and "error" in attio_data:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f":warning: *Attio error:* {attio_data['error']}",
                },
            }
        )
    else:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": ":warning: Attio data unavailable.",
                },
            }
        )

    blocks.append({"type": "divider"})

    # ── LinkedIn section ─────────────────────────────────────────────────
    if linkedin_data and not linkedin_data.get("error"):
        spend = linkedin_data["total_spend"]
        date_range = linkedin_data.get("date_range", "")
        rows = linkedin_data.get("row_count", 0)

        li_lines = [":linkedin: *LinkedIn Ad Spend*", ""]
        li_lines.append(f"*Total Spend:* {_fmt_currency(spend)}")
        if date_range:
            li_lines.append(f"*Period:* {date_range}")
        li_lines.append(f"_{rows} campaign row{'s' if rows != 1 else ''}_")

        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(li_lines)},
            }
        )
    elif linkedin_data and linkedin_data.get("error"):
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f":warning: *LinkedIn CSV error:* {linkedin_data['error']}",
                },
            }
        )
    else:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        ":information_source: No LinkedIn spend data. "
                        "Upload a Campaign Manager CSV export to this channel, "
                        "or set `LINKEDIN_CSV_PATH` in the environment."
                    ),
                },
            }
        )

    # ── Footer ───────────────────────────────────────────────────────────
    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"Generated at {now.strftime('%H:%M UTC')}  •  /pipeline-report",
                }
            ],
        }
    )

    return blocks
