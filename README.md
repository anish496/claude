# Pipeline Slackbot

A Slack bot that posts S0, S1, and total pipeline data from **Attio** alongside **LinkedIn ad spend** from a Campaign Manager CSV export.

## Features

| Feature | Details |
|---|---|
| `/pipeline-report` | Slash command — posts the report to the current channel |
| Scheduled report | Auto-posts on a cron schedule (default: Monday 9 AM ET) |
| CSV upload | Upload any LinkedIn Campaign Manager CSV to a channel; the bot parses it and posts a full report |

## Example report

```
Pipeline Report  —  February 22, 2026
──────────────────────────────────────
📊 Attio Pipeline

S0 – Prospecting: 18 deals — $720K
S1 – Qualified: 9 deals — $415K

📁 Total Pipeline: 42 deals — $1.8M
──────────────────────────────────────
LinkedIn Ad Spend

Total Spend: $14,300
Period: 2026-02-01 → 2026-02-22
22 campaign rows
```

---

## Setup

### 1. Create a Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → **From scratch**.
2. Under **OAuth & Permissions → Bot Token Scopes**, add:
   - `chat:write`
   - `commands`
   - `files:read`
3. Under **Slash Commands**, create `/pipeline-report` (Request URL can be anything — we use Socket Mode).
4. Under **Event Subscriptions → Subscribe to bot events**, add:
   - `file_shared`
5. Under **Socket Mode**, enable it and generate an **App-Level Token** with the `connections:write` scope.
6. Install the app to your workspace and copy the **Bot Token** (`xoxb-...`) and **App-Level Token** (`xapp-...`).

### 2. Get an Attio API key

In Attio: **Settings → API Keys → Create API Key**.
The key needs at minimum **read** access to your deals object.

### 3. Configure environment variables

```bash
cp .env.example .env
# Edit .env with your credentials
```

Key variables:

| Variable | Description |
|---|---|
| `SLACK_BOT_TOKEN` | Bot token (`xoxb-...`) |
| `SLACK_APP_TOKEN` | App-level token for Socket Mode (`xapp-...`) |
| `SLACK_REPORT_CHANNEL` | Channel ID for scheduled reports |
| `ATTIO_API_KEY` | Attio API key |
| `ATTIO_S0_STAGE` | Stage name/substring for S0 in Attio (e.g. `"S0"`) |
| `ATTIO_S1_STAGE` | Stage name/substring for S1 in Attio (e.g. `"S1"`) |
| `ATTIO_EXCLUDE_STAGES` | Comma-separated stages to exclude from pipeline total |
| `LINKEDIN_CSV_PATH` | (Optional) path to a LinkedIn CSV for scheduled reports |
| `REPORT_SCHEDULE_CRON` | Cron expression (default `0 9 * * 1` = Monday 9 AM) |
| `REPORT_TIMEZONE` | Timezone (default `America/New_York`) |

### 4. Install dependencies & run

```bash
pip install -r requirements.txt
python src/app.py
```

---

## LinkedIn CSV

The bot accepts exports from **LinkedIn Campaign Manager → Reports → Export**.
Upload the CSV file to any Slack channel where the bot is present, and it will automatically detect it and post a report.

For scheduled reports, set `LINKEDIN_CSV_PATH` to point to your latest export.

> **Tip:** If you run weekly reports, replace the file at `LINKEDIN_CSV_PATH` each week before the scheduled post time.

---

## Attio stage configuration

The bot matches stages using **case-insensitive substring matching**.
For example, if your Attio stage is named `"S0 – Prospecting"`, setting `ATTIO_S0_STAGE=S0` will match it.

To find your exact stage names, open Attio → your Deals object → look at the Stage field values.

---

## Project structure

```
├── src/
│   ├── app.py              # Slack Bolt app, slash command, scheduler, CSV handler
│   ├── attio_client.py     # Attio REST API client
│   ├── linkedin_report.py  # LinkedIn CSV parser
│   └── report_builder.py   # Slack Block Kit message builder
├── requirements.txt
├── .env.example
└── README.md
```
