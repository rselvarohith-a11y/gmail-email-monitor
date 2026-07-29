# Gmail Email Monitor for Windows

This private, local Python project checks Gmail for new inbox messages, skips spam and promotions, uses AI to identify work/school or financial messages that need action, and raises a Windows desktop notification. It is read-only: it never deletes, labels, archives, sends, or changes email.

## What you need

- Windows 10/11 and Python 3.11+.
- A Gmail account.
- Either an OpenAI API key **or** [Ollama](https://ollama.com/) running locally.
- A Google Cloud project for the one-time Gmail OAuth consent flow.

## Setup

1. Open PowerShell in this folder, then create and activate a virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. Copy `config.example.toml` to `config.toml`. Choose one AI option:

   - **OpenAI (default):** copy `.env.example` to `.env`, then set `OPENAI_API_KEY` to your own API key. Keep `provider = "openai"`. The configured model name must be available in your API account.
   - **Ollama (local/no per-message API charge):** install and run Ollama, pull a capable local model (for example `ollama pull llama3.2`), then set `provider = "ollama"` and `model = "llama3.2"` in `config.toml`.

3. Set up Google OAuth:

   1. In [Google Cloud Console](https://console.cloud.google.com/), create/select a project and enable **Gmail API**.
   2. Open **Google Auth platform**. Complete Branding/Audience/Data Access. For a personal Gmail account, select **External** and add `r.selvarohith@gmail.com` as a test user while the app is in testing.
   3. Under **Clients**, create an OAuth client of type **Desktop app**, download its JSON, and save it here as `credentials.json`.
   4. Authorize once (a browser opens; select the Gmail account you want to monitor):

      ```powershell
      python .\gmail_monitor.py --authorize
      ```

   This creates `token.json`, containing a refresh token. Treat both JSON files as private; they are excluded by `.gitignore`.

4. Test without desktop alerts:

   ```powershell
   python .\gmail_monitor.py --dry-run
   ```

   The default first run creates a baseline, so it will not notify for old unread mail. Subsequent runs only process messages it has not seen. Set `baseline_on_first_run = false` if you do want the existing unread messages analyzed.

5. Run normally:

   ```powershell
   python .\gmail_monitor.py
   ```

## Windows Task Scheduler (every hour)

1. Open **Task Scheduler** → **Create Task** (not Basic Task).
2. On **General**, give it a name such as `Gmail Attention Monitor`; choose **Run only when user is logged on** so notifications can appear.
3. On **Triggers**, choose **New** → *Begin the task: On a schedule* → Daily → **Repeat task every: 1 hour**, for *1 day*.
4. On **Actions**, choose **New** → *Start a program*:

   - **Program/script:** `C:\full\path\to\gmail-email-monitor\.venv\Scripts\python.exe`
   - **Add arguments:** `gmail_monitor.py`
   - **Start in:** `C:\full\path\to\gmail-email-monitor`

   Use the actual absolute folder path. The **Start in** field is important because it keeps credentials and state together.
5. On **Settings**, enable *Run task as soon as possible after a scheduled start is missed*. Click OK, then right-click the task → **Run** to confirm it works.

Task Scheduler should not be set to “Run whether user is logged on or not” if you expect visible desktop alerts; a background/non-interactive task cannot reliably display them.

## Privacy and behavior

- Gmail access uses only `gmail.readonly`. Google OAuth grants the app access; it never sees your Gmail password.
- With OpenAI selected, the sender, subject, date, and first 12,000 characters of each new matching email are sent to the OpenAI API for classification. Use Ollama if email content must remain on the PC.
- Gmail `SPAM`, `TRASH`, and `CATEGORY_PROMOTIONS` messages are skipped. Newsletters or receipts may also be rejected by the AI when they do not need action.
- `state.json` records processed Gmail message IDs. Delete it only if you deliberately want to process matching messages again.

## Troubleshooting

- **`Missing credentials.json`:** create/download a Google OAuth *Desktop app* client, not a web client.
- **`authorization is missing or expired`:** run `python gmail_monitor.py --authorize` again.
- **No notification:** run normally from PowerShell first; make sure Windows notifications are enabled and Task Scheduler is set to run only while logged on.
- **OpenAI error:** confirm `OPENAI_API_KEY` in `.env`, API billing/access, and the configured model name.
- **Ollama error:** ensure `ollama serve` is running and the model has been pulled.

## References

- [Google’s Gmail API Python OAuth quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python)
- [Gmail search and filtering](https://developers.google.com/workspace/gmail/api/guides/filtering)
- [Gmail system labels](https://developers.google.com/workspace/gmail/api/guides/labels)
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
