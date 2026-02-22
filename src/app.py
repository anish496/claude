"""
Slack bot that reports S0, S1, and pipeline data from Attio
plus LinkedIn ad spend from a CSV export.

Features
--------
1. /pipeline-report slash command – posts the report to the current channel.
2. Scheduled report – posts to SLACK_REPORT_CHANNEL on a cron schedule.
3. CSV upload listener – when any CSV file is shared in a channel where the
   bot is present, parse it as a LinkedIn spend export and reply in-thread.

Setup
-----
Copy .env.example → .env, fill in credentials, then:

    pip install -r requirements.txt
    python src/app.py
"""
from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

import requests as http_requests
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from attio_client import client_from_env
from linkedin_report import parse_linkedin_csv
from report_builder import build_report_blocks

# ── Bootstrap ──────────────────────────────────────────────────────────────────
load_dotenv()
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Slack app ──────────────────────────────────────────────────────────────────
app = App(token=os.environ["SLACK_BOT_TOKEN"])

# ── Config ─────────────────────────────────────────────────────────────────────
REPORT_CHANNEL = os.environ["SLACK_REPORT_CHANNEL"]
S0_STAGE = os.getenv("ATTIO_S0_STAGE", "S0")
S1_STAGE = os.getenv("ATTIO_S1_STAGE", "S1")
EXCLUDE_STAGES = [
    s.strip()
    for s in os.getenv("ATTIO_EXCLUDE_STAGES", "Closed Won,Closed Lost").split(",")
    if s.strip()
]
S0_LABEL = os.getenv("ATTIO_S0_LABEL", S0_STAGE)
S1_LABEL = os.getenv("ATTIO_S1_LABEL", S1_STAGE)
LINKEDIN_CSV_PATH = os.getenv("LINKEDIN_CSV_PATH", "")
REPORT_SCHEDULE_CRON = os.getenv("REPORT_SCHEDULE_CRON", "0 9 * * 1")  # Monday 9 AM
REPORT_TIMEZONE = os.getenv("REPORT_TIMEZONE", "America/New_York")


# ── Core report generation ──────────────────────────────────────────────────────

def generate_report(linkedin_source=None) -> list[dict]:
    """
    Fetch Attio data + LinkedIn data and return Slack Block Kit blocks.

    Args:
        linkedin_source: Path/bytes for LinkedIn CSV, or None to use env path.
    """
    # --- Attio ---
    attio_data: dict | None = None
    try:
        client = client_from_env()
        attio_data = client.get_pipeline_summary(
            s0_stage=S0_STAGE,
            s1_stage=S1_STAGE,
            exclude_stages=EXCLUDE_STAGES,
        )
    except Exception as exc:
        logger.error("Failed to fetch Attio data: %s", exc)
        attio_data = {"error": str(exc)}

    # --- LinkedIn ---
    linkedin_data: dict | None = None
    source = linkedin_source or LINKEDIN_CSV_PATH
    if source:
        try:
            linkedin_data = parse_linkedin_csv(source)
        except Exception as exc:
            logger.error("Failed to parse LinkedIn CSV: %s", exc)
            linkedin_data = {"error": str(exc)}

    return build_report_blocks(
        attio_data=attio_data,
        linkedin_data=linkedin_data,
        s0_label=S0_LABEL,
        s1_label=S1_LABEL,
    )


# ── Slash command ───────────────────────────────────────────────────────────────

@app.command("/pipeline-report")
def handle_pipeline_report(ack, respond, client, command):
    """Respond to /pipeline-report with the current pipeline summary."""
    ack()  # Acknowledge within 3 seconds

    try:
        blocks = generate_report()
        respond(
            blocks=blocks,
            text="Pipeline Report",  # fallback for notifications
            response_type="in_channel",
        )
    except Exception as exc:
        logger.exception("Error generating report for slash command")
        respond(text=f":x: Error generating report: {exc}", response_type="ephemeral")


# ── Scheduled report ────────────────────────────────────────────────────────────

def post_scheduled_report():
    """Called by APScheduler; posts the report to SLACK_REPORT_CHANNEL."""
    logger.info("Posting scheduled pipeline report to %s", REPORT_CHANNEL)
    try:
        blocks = generate_report()
        app.client.chat_postMessage(
            channel=REPORT_CHANNEL,
            blocks=blocks,
            text="Pipeline Report",
        )
        logger.info("Scheduled report posted successfully.")
    except Exception:
        logger.exception("Failed to post scheduled report")


# ── LinkedIn CSV upload handler ─────────────────────────────────────────────────

@app.event("file_shared")
def handle_file_shared(event, client, logger):
    """
    When a CSV is uploaded to any channel where the bot is present,
    parse it as a LinkedIn Campaign Manager export and reply in-thread.
    """
    file_id = event.get("file_id")
    channel_id = event.get("channel_id")
    if not file_id or not channel_id:
        return

    try:
        file_info = client.files_info(file=file_id)
        file_obj = file_info["file"]
    except Exception as exc:
        logger.warning("Could not retrieve file info for %s: %s", file_id, exc)
        return

    filename: str = file_obj.get("name", "")
    if not filename.lower().endswith(".csv"):
        return  # Ignore non-CSV uploads

    logger.info("Received CSV upload: %s (file_id=%s)", filename, file_id)

    # Download the file using the bot token
    download_url = file_obj.get("url_private_download") or file_obj.get("url_private")
    if not download_url:
        logger.warning("No download URL for file %s", file_id)
        return

    try:
        resp = http_requests.get(
            download_url,
            headers={"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"},
            timeout=30,
        )
        resp.raise_for_status()
        csv_bytes = resp.content
    except Exception as exc:
        logger.error("Failed to download file %s: %s", file_id, exc)
        client.chat_postMessage(
            channel=channel_id,
            text=f":x: Could not download the file: {exc}",
        )
        return

    # Parse and respond
    try:
        linkedin_data = parse_linkedin_csv(csv_bytes)
    except Exception as exc:
        client.chat_postMessage(
            channel=channel_id,
            text=f":x: Error parsing LinkedIn CSV: {exc}",
        )
        return

    if linkedin_data.get("error"):
        client.chat_postMessage(
            channel=channel_id,
            text=(
                f":warning: This CSV doesn't look like a LinkedIn spend export "
                f"(could not find a spend column).\n`{linkedin_data['error']}`"
            ),
        )
        return

    # Build a full report using the uploaded CSV for LinkedIn data
    blocks = generate_report(linkedin_source=csv_bytes)
    client.chat_postMessage(
        channel=channel_id,
        blocks=blocks,
        text=f"Pipeline + LinkedIn Spend Report (from {filename})",
    )


# ── Entry point ─────────────────────────────────────────────────────────────────

def main():
    # Start APScheduler for the cron-based report
    scheduler = BackgroundScheduler(timezone=REPORT_TIMEZONE)
    try:
        trigger = CronTrigger.from_crontab(REPORT_SCHEDULE_CRON, timezone=REPORT_TIMEZONE)
    except ValueError as exc:
        logger.error("Invalid REPORT_SCHEDULE_CRON '%s': %s", REPORT_SCHEDULE_CRON, exc)
        raise

    scheduler.add_job(post_scheduled_report, trigger, id="pipeline_report", replace_existing=True)
    scheduler.start()
    logger.info(
        "Scheduler started. Report cron: '%s' (%s)", REPORT_SCHEDULE_CRON, REPORT_TIMEZONE
    )

    # Start the Slack Socket Mode handler (blocking)
    app_token = os.environ["SLACK_APP_TOKEN"]
    logger.info("Starting Slack Socket Mode handler…")
    handler = SocketModeHandler(app, app_token)
    try:
        handler.start()
    finally:
        scheduler.shutdown()


if __name__ == "__main__":
    main()
