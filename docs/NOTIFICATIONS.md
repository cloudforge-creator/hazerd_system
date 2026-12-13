# Gmail and WhatsApp notification setup

The academic prototype sends notifications asynchronously. Provider acceptance is
not proof of delivery, and the channels are not certified safety mechanisms.
Use consenting recipients and never send real emergency claims during simulation.

## Local configuration (PowerShell)

Run these commands from the repository root in the activated Python environment.

Gmail only (no additional dependency):

```powershell
Copy-Item data/notifications.gmail.example.json data/notifications.gmail.json
$env:HAZARD_SMTP_USER = "YOUR_EMAIL@gmail.com"
$env:HAZARD_SMTP_PASS = Read-Host "Gmail app password"
```

Edit the local JSON sender and recipient addresses. Enable 2-Step Verification
and generate an app password at https://myaccount.google.com/apppasswords if
available for your account. Do not use your normal Google password.

WhatsApp only:

```powershell
python -m pip install -r requirements-notifications.txt
Copy-Item data/notifications.whatsapp.example.json data/notifications.whatsapp.json
$env:HAZARD_WA_SID = "YOUR_ACCOUNT_SID"
$env:HAZARD_WA_TOKEN = Read-Host "Twilio auth token"
```

Activate and join the Twilio Sandbox: https://www.twilio.com/docs/whatsapp/sandbox .
Verify the sandbox sender and enter consenting recipients as international + numbers
in the local JSON. Send an inbound message to open the 24-hour service window.
For approved business-initiated alerts outside this window, configure an approved
content_sid template with variables 1 (subject) and 2 (details). The sandbox/trial
may restrict template choice; custom templates require appropriate sender setup.
Twilio charges and provider restrictions may apply.

For both channels, copy data/notifications.both.example.json to
data/notifications.both.json, edit both sections, and set both sets of environment
variables. Local JSON configurations are gitignored. Never commit credentials.
Read-Host above does not mask input in Windows PowerShell 5.1; use a private terminal.

## Test independently

```powershell
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.gmail.json'); print(s); assert n; print(n.send('[TEST] Hazard System','SIMULATION test only'))"
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.whatsapp.json'); print(s); assert n; print(n.send('[TEST] Hazard System','SIMULATION test only'))"
```

Verify the actual recipient inbox or WhatsApp conversation, not just the count.

## Run the application

```powershell
python -m src.main --sim --scenario gas_leak --dashboard --notify-config data/notifications.gmail.json
python -m src.main --sim --scenario gas_leak --dashboard --notify-config data/notifications.whatsapp.json
python -m src.main --sim --scenario gas_leak --dashboard --notify-config data/notifications.both.json
```

Use one command at a time and stop the previous instance. Test and warning subjects
route to admins; critical/emergency subjects route to admin and user lists.
The same recipient in both lists can receive duplicate messages. The existing
router isolates channel failures but reports overall success if another channel
succeeds; per-channel delivery tracking and provider delivery receipts are not
implemented. Network retries may duplicate messages. Real delivery is unverified.
