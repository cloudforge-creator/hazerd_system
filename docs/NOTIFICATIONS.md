# Gmail, WhatsApp and notification setup

[Back to README](../README.md) · [Deployment](DEPLOY.md)

The software has a local log notifier and optional asynchronous external channels: Gmail/email (SMTP), Twilio WhatsApp, Telegram and webhook. Provider acceptance is not proof of recipient delivery. These channels are not certified safety mechanisms. Main's default is `data/notifications.json`; individual files require the `--notify-config` argument.

Run from the repository root in an activated Python 3.10 venv. The example JSON files contain placeholders only; keep real recipient/credential data private. Use consenting test recipients and clearly label simulation messages. The normal software demo uses `--no-notify` to avoid external messages.

## 1. Gmail only

```powershell
Copy-Item data/notifications.gmail.example.json data/notifications.gmail.json
notepad data/notifications.gmail.json

$env:HAZARD_SMTP_USER = "YOUR_EMAIL@gmail.com"
$pw = Read-Host "Gmail app password" -AsSecureString
$env:HAZARD_SMTP_PASS = ([pscredential]::new("smtp", $pw)).GetNetworkCredential().Password -replace '\s',''
Remove-Variable pw
```

Set `from` to the permitted sender and fill `admin_to` / `user_to` with consenting recipients in the local JSON. The example uses `smtp.gmail.com`, port 587 and TLS (STARTTLS). Gmail SMTP uses the Python standard library; no Twilio package is needed. Enable 2-Step Verification and obtain an app password if your account allows it at https://myaccount.google.com/apppasswords . Do not use your normal Google password. The read prompt masks input; environment variables still contain plaintext for this shell and child processes, so treat the terminal as private.

## 2. WhatsApp only

```powershell
python -m pip install -r requirements-notifications.txt
Copy-Item data/notifications.whatsapp.example.json data/notifications.whatsapp.json
notepad data/notifications.whatsapp.json

$env:HAZARD_WA_SID = "YOUR_TWILIO_ACCOUNT_SID"
$token = Read-Host "Twilio auth token" -AsSecureString
$env:HAZARD_WA_TOKEN = ([pscredential]::new("twilio", $token)).GetNetworkCredential().Password
Remove-Variable token
```

Activate and join the [Twilio WhatsApp sandbox](https://www.twilio.com/docs/whatsapp/sandbox), verify the sandbox sender in your account and enter consenting recipient numbers in E.164 format (international `+` followed by digits). Follow provider enrollment/verification instructions. The example sender is a placeholder/example and must match your configured sandbox or approved sender. Send an inbound message to open the provider's service window if using free-form messages. Outside the service window, an approved `content_sid` template with variables 1 (subject) and 2 (details) is required where applicable. Sandbox/trial restrictions, template approval and charges may apply. The project implements the API adapter; it does not establish that a particular account or phone number is eligible.

## 3. Both channels

```powershell
Copy-Item data/notifications.both.example.json data/notifications.both.json
notepad data/notifications.both.json
```

Configure both JSON sections and set both sets of environment variables in the same PowerShell session using the commands above. Install the optional Twilio requirements. Use individual configs to troubleshoot either provider without involving the other.

## 4. Check configuration and test independently

First perform a non-sending configuration check:

```powershell
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.gmail.json'); print(s); print('router:', bool(n))"
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.whatsapp.json'); print(s); print('router:', bool(n))"
```

A router being present or a status such as `email enabled` does **not** verify login credentials, connectivity or recipients. Only run the following with your correctly configured, consenting test recipients; these commands actually request provider messages:

```powershell
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.gmail.json'); print(s); assert n; print(n.send('[TEST] Hazard System','SIMULATION test only'))"
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.whatsapp.json'); print(s); assert n; print(n.send('[TEST] Hazard System','SIMULATION test only'))"
```

Verify the actual recipient inbox or WhatsApp conversation, not just the count. Check your spam folder or provider logs when appropriate. A test result of zero may mean no recipient list is configured.

## 5. Run and observe

When you explicitly want to enable notifications in a demonstration with consenting recipients, use the normal scenario (no planned hazard) and the Configuration page's **Send test notification** button.

```powershell
python -m src.main --sim --scenario normal --dashboard --notify-config data/notifications.gmail.json
python -m src.main --sim --scenario normal --dashboard --notify-config data/notifications.whatsapp.json
python -m src.main --sim --scenario normal --dashboard --notify-config data/notifications.both.json
```

Use one command at a time and stop the previous instance. If a hazard scenario is deliberately selected with external notifications enabled, the real recipients may receive hazard alerts; label and arrange a controlled demonstration in advance. The application may send messages for unexpected decisions even in a normal scenario. Add `--no-notify` when no external message should be sent.

The system log records `notify_ok` or `notify_failed` when the asynchronous worker processes a request. Its counts and provider acceptance are not delivery receipts. Test and warning subjects route to admins; CRITICAL/emergency subjects route to admin and user lists. The same recipient in both lists can receive duplicate messages. The router isolates failing channels, but reports overall success when another channel succeeds; it lacks detailed per-channel delivery receipts. Retries can duplicate messages and bounded queues can drop them. Normal shutdown tries to flush messages but cannot guarantee delivery.

## Troubleshooting

| Symptom | Check |
|---|---|
| `No notification channel is configured` or `no notification config (...)` | Check working directory and file name; the `.example.json` is not the local config; copy it to the exact path used by `--notify-config`. Use `Test-Path data/notifications.gmail.json`. |
| `email enabled` but SMTP authentication fails | Check Gmail account, app password and 2-Step Verification; re-enter in the current shell. Avoid pasting credentials into chat/logs. |
| Gmail receives nothing | Check `admin_to`, sender, configured SMTP login, network and actual recipient inbox; the router may be loaded without a successful login. |
| WhatsApp skipped | Set SID/token in current shell, verify sender and install `requirements-notifications.txt`. |
| WhatsApp provider rejects message | Confirm account/sandbox setup, recipient join/consent, international format, service window or approved template. Do not bypass provider restrictions. |
| Changed config has no effect | Restart the running application from that shell; check explicit config path. |
| Dashboard test queued, no result | Check system logs, queue status and provider connectivity; queued is not delivered. |

Other channels are configured from [data/notifications.example.json](../data/notifications.example.json). Follow the field names in that file and provide Telegram/webhook secrets via the named environment variables. External providers are optional, not a requirement for software simulation.

When finished, stop the application and clear secrets from your current shell:

```powershell
Remove-Item Env:HAZARD_SMTP_PASS, Env:HAZARD_WA_TOKEN -ErrorAction SilentlyContinue
```

Never commit real recipient JSON files, passwords, tokens, app passwords or personal logs. Rotate any accidentally exposed credential through the provider. Real recipient delivery remains unverified in the project baseline.
