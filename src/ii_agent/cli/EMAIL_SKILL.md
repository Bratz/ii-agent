---
description: "Email CLI for sending, searching, reading, and drafting emails via ii-mail"
openclaw:
  emoji: "📧"
  requires:
    bins:
      - ii-mail
    env:
      - II_MAIL_USER
  install:
    - id: pip
      kind: pip
      package: ii-agent[cli]
      bins:
        - ii-mail
      label: "Install ii-mail (pip)"
---

# ii-mail

Use `ii-mail` for email operations: send, draft, search, read, and list folders.
All commands output JSON for easy parsing.

## Prerequisites

The following environment variables MUST be set:
- `II_MAIL_USER` — email username / address
- `II_MAIL_PASSWORD` — email password or app-password
- `II_MAIL_FROM` — from address (defaults to II_MAIL_USER)

Optional overrides:
- `II_MAIL_SMTP_HOST` (default: smtp.gmail.com)
- `II_MAIL_SMTP_PORT` (default: 587)
- `II_MAIL_IMAP_HOST` (default: imap.gmail.com)
- `II_MAIL_IMAP_PORT` (default: 993)

## Commands

### Send an email
```bash
ii-mail send --to "recipient@example.com" --subject "Meeting Tomorrow" --body "Hi, let's meet at 3pm."
ii-mail send --to "a@b.com" --subject "Report" --body "<h1>Q4 Report</h1>" --html
ii-mail send --to "a@b.com" --subject "FYI" --body "See below" --cc "c@d.com,e@f.com"
ii-mail send --to "a@b.com" --subject "Private" --body "Confidential" --bcc "boss@corp.com"
```

### Save a draft
```bash
ii-mail draft --to "recipient@example.com" --subject "Follow Up" --body "Draft body here"
```

### Search emails
```bash
# Search recent emails (IMAP search syntax)
ii-mail search --query "UNSEEN" --max 5
ii-mail search --query '(FROM "alice@example.com")' --max 10
ii-mail search --query '(SINCE "01-Mar-2026")' --folder "INBOX"
ii-mail search --query '(SUBJECT "invoice")' --max 20
ii-mail search --query "ALL" --folder "[Gmail]/Sent Mail" --max 5
```

### Read a specific email
```bash
# Use the UID from search results
ii-mail read --uid 12345
ii-mail read --uid 12345 --folder "[Gmail]/Sent Mail"
```

### List folders
```bash
ii-mail folders
```

### Show configuration
```bash
ii-mail config --show
```

## Output Format

All commands return JSON to stdout. Errors are printed to stderr with exit code 1.

**Send response:**
```json
{"status": "sent", "to": "a@b.com", "subject": "Hi", "timestamp": "2026-03-08T10:30:00Z"}
```

**Search response:**
```json
{"results": [{"uid": "123", "from": "Alice <a@b.com>", "subject": "Hi", "date": "..."}], "count": 1}
```

**Read response:**
```json
{"uid": "123", "from": "Alice <a@b.com>", "subject": "Hi", "date": "...", "body": "..."}
```

## Important Notes

- Use the `exec` tool to run `ii-mail` commands
- Always confirm with the user before sending emails
- Never send emails to addresses not explicitly approved by the user
- When drafting, save to drafts and tell the user where to find it
- For Gmail, use app-passwords (not regular passwords)
- Body text is capped at 5000 characters when reading
