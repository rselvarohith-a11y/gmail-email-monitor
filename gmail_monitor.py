"""Private Gmail attention monitor for Windows.

Reads Gmail with the read-only OAuth scope, sends selected message text to the
configured AI provider, and shows a Windows notification only when action is needed.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from email.utils import parseaddr
from pathlib import Path
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from telegram_notify import send_message

ROOT = Path(__file__).resolve().parent
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
DEFAULT_CONFIG: dict[str, Any] = {
    "monitor": {"max_messages_per_run": 25, "baseline_on_first_run": True, "include_read_messages": False},
    "ai": {"provider": "openai", "model": "gpt-5-mini", "ollama_url": "http://localhost:11434/api/chat"},
    "notifications": {"enabled": True, "title": "Email needs attention"},
}

SYSTEM_PROMPT = """You triage a personal Gmail inbox. Decide whether this message needs
the user's attention now or soon. Relevant categories are WORK_SCHOOL and FINANCIAL.
WORK_SCHOOL includes employers, recruiters, classes, universities, assignments, deadlines,
or professional work. FINANCIAL includes bills, banking, payments, tax, insurance, fraud,
or a purchase that needs action. Ignore marketing, newsletters, receipts with no action,
shipping updates with no action, and FYI-only messages. Do not infer facts not in the email.
Return the requested JSON only."""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "needs_attention": {"type": "boolean"},
        "category": {"type": "string", "enum": ["WORK_SCHOOL", "FINANCIAL", "OTHER"]},
        "urgency": {"type": "string", "enum": ["LOW", "NORMAL", "HIGH"]},
        "summary": {"type": "string"},
        "action": {"type": "string"},
    },
    "required": ["needs_attention", "category", "urgency", "summary", "action"],
}


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def load_config() -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    path = ROOT / "config.toml"
    if not path.exists():
        raise SystemExit("Missing config.toml. Copy config.example.toml to config.toml first.")
    try:
        import tomllib
    except ModuleNotFoundError:
        raise SystemExit("Python 3.11 or newer is required (for TOML support).")
    supplied = tomllib.loads(path.read_text(encoding="utf-8"))
    for section, values in supplied.items():
        if section in config and isinstance(values, dict):
            config[section].update(values)
    return config


def gmail_service(interactive: bool):
    token_path, credentials_path = ROOT / "token.json", ROOT / "credentials.json"
    creds = Credentials.from_authorized_user_file(token_path, SCOPES) if token_path.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        elif interactive:
            if not credentials_path.exists():
                raise SystemExit("Missing credentials.json. Download a Desktop OAuth client from Google Cloud.")
            creds = InstalledAppFlow.from_client_secrets_file(credentials_path, SCOPES).run_local_server(port=0)
        else:
            raise SystemExit("Gmail authorization is missing or expired. Run: python gmail_monitor.py --authorize")
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def header(message: dict[str, Any], name: str) -> str:
    return next((h["value"] for h in message["payload"].get("headers", []) if h["name"].lower() == name.lower()), "")


def extract_text(part: dict[str, Any]) -> str:
    mime = part.get("mimeType", "")
    data = part.get("body", {}).get("data")
    if mime == "text/plain" and data:
        return base64.urlsafe_b64decode(data + "===").decode("utf-8", errors="replace")
    for child in part.get("parts", []):
        text = extract_text(child)
        if text:
            return text
    return ""


def email_context(message: dict[str, Any]) -> str:
    body = extract_text(message["payload"]).strip()
    # Limiting text controls cost and avoids sending signatures/long histories unnecessarily.
    body = body[:12000]
    return "\n".join([f"From: {header(message, 'From')}", f"Subject: {header(message, 'Subject')}", f"Date: {header(message, 'Date')}", "\nBody:\n" + body])


def validate_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict) or any(k not in result for k in SCHEMA["required"]):
        raise ValueError("AI returned an incomplete classification")
    if result["category"] not in {"WORK_SCHOOL", "FINANCIAL", "OTHER"} or result["urgency"] not in {"LOW", "NORMAL", "HIGH"}:
        raise ValueError("AI returned invalid category or urgency")
    result["needs_attention"] = bool(result["needs_attention"])
    return result


def classify_openai(context: str, model: str) -> dict[str, Any]:
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set in .env")
    from openai import OpenAI
    client = OpenAI()
    response = client.responses.create(
        model=model,
        input=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": context}],
        text={"format": {"type": "json_schema", "name": "email_triage", "strict": True, "schema": SCHEMA}},
    )
    return validate_result(json.loads(response.output_text))


def classify_ollama(context: str, config: dict[str, Any]) -> dict[str, Any]:
    payload = {"model": config["model"], "stream": False, "format": SCHEMA,
               "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": context}]}
    response = requests.post(config["ollama_url"], json=payload, timeout=90)
    response.raise_for_status()
    return validate_result(json.loads(response.json()["message"]["content"]))


def classify(context: str, config: dict[str, Any]) -> dict[str, Any]:
    ai = config["ai"]
    if ai["provider"].lower() == "openai":
        return classify_openai(context, ai["model"])
    if ai["provider"].lower() == "ollama":
        return classify_ollama(context, ai)
    raise RuntimeError('ai.provider must be "openai" or "ollama"')


def notify(title: str, message: str) -> None:
    try:
        from plyer import notification
        notification.notify(title=title, message=message[:256], app_name="Gmail Monitor", timeout=12)
    except Exception as exc:
        print(f"Notification failed: {exc}", file=sys.stderr)


def load_state() -> dict[str, Any]:
    path = ROOT / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"initialized": False, "seen_ids": []}


def save_state(state: dict[str, Any]) -> None:
    state["seen_ids"] = state["seen_ids"][-1000:]
    (ROOT / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def run(dry_run: bool = False) -> int:
    load_env()
    config = load_config()
    service = gmail_service(interactive=False)

    query = "in:inbox -label:spam -label:trash -category:promotions"
    if not config["monitor"]["include_read_messages"]:
        query += " is:unread"

    listed = service.users().messages().list(
        userId="me",
        q=query,
        maxResults=int(config["monitor"]["max_messages_per_run"]),
    ).execute()

    state = load_state()
    new_ids = []

    for item in reversed(listed.get("messages", [])):
        if item["id"] not in state["seen_ids"]:
            new_ids.append(item["id"])

    if not state["initialized"] and config["monitor"]["baseline_on_first_run"]:
        state["initialized"] = True
        state["seen_ids"].extend(new_ids)
        save_state(state)
        print(
            f"Baseline created: {len(new_ids)} existing matching messages marked as seen; no alerts sent."
        )
        return 0

    for message_id in new_ids:

        message = service.users().messages().get(
            userId="me",
            id=message_id,
            format="full",
        ).execute()

        labels = set(message.get("labelIds", []))
        if {"SPAM", "TRASH", "CATEGORY_PROMOTIONS"} & labels:
            continue

        try:
            result = classify(email_context(message), config)
        except Exception as exc:
            print(f"Could not analyze {message_id}: {exc}", file=sys.stderr)
            continue

        sender = parseaddr(header(message, "From"))[0] or header(message, "From")
        subject = header(message, "Subject") or "(no subject)"

        print(
            f"{result['category']} | "
            f"{result['urgency']} | "
            f"{sender} | "
            f"{subject} | "
            f"attention={result['needs_attention']}"
        )

        if result["needs_attention"] and config["notifications"]["enabled"] and not dry_run:

            note = (
                f"{sender}: {subject}\n"
                f"{result['summary']}\n"
                f"Action: {result['action']}"
            )

            # Windows notification
            notify(config["notifications"]["title"], note)

            # Telegram notification
            try:
                send_message(
                    f"""🚨 IMPORTANT EMAIL

👤 From:
{sender}

📌 Subject:
{subject}

🧠 Summary:
{result['summary']}

✅ Action:
{result['action']}
"""
                )
                print("Telegram notification sent.")
            except Exception as exc:
                print(f"Telegram Error: {exc}")

        state["seen_ids"].append(message_id)

    state["initialized"] = True
    save_state(state)

    print(f"Checked {len(new_ids)} new matching message(s).")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor Gmail for messages that need attention.")
    parser.add_argument("--authorize", action="store_true", help="Open the one-time Google OAuth sign-in flow.")
    parser.add_argument("--dry-run", action="store_true", help="Classify and print results, but do not show notifications.")
    args = parser.parse_args()
    if args.authorize:
        gmail_service(interactive=True)
        print("Gmail authorization saved. You can now run the monitor.")
        return 0
    return run(dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())

