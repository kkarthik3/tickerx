---
id: accounts-roles-security
title: Accounts, roles and keeping credentials safe
track: platform
order: 1
pages: /settings/profile, /settings/users, /settings/secrets, /settings/audit
related: data-sources-and-jobs, platform-tour, tips-scams-sebi
summary: The three roles, where broker keys are kept, and what the audit log records.
---
The platform has three **roles**. Each can do everything the one before it can.

| Role | Can |
|---|---|
| **Viewer** | Read every market, research and strategy page; run read-only analyses; keep their own watchlists, holdings, funds and alerts |
| **Trader** | Also save desk actions (day-trade log, risk settings, paper positions) and run heavy jobs: the Scanner, back-tests, lab downloads |
| **Admin** | Also manage users, credentials, data sources, global settings, the scheduler and the audit log |

A page above your role says which role it needs, and the server refuses its data too: hiding a menu item is not the only protection.

## Your account
On **My Profile** you can change your password (at least 10 characters) and turn animations off. Use a password you do not use anywhere else.

## Credentials
Broker API keys and tokens are **secrets**. Here they are:

- stored in the operating system's protected store (Windows Credential Manager), never in the database (servers without one use an encrypted file instead);
- **write-only**: once saved, the value is never shown again, only its name and when it changed.

Good habits:

- Never paste keys into chats, notes, screenshots or shared files.
- Give an API key only the permissions it needs. Read-only is enough here: the platform never places orders.
- If a key may have leaked, revoke it at the broker and create a new one.

## Users
Admins add users, change roles, reset passwords and disable accounts. The last active admin cannot be removed, so the platform can never be left without one.

## The audit log
Admins can review up to 300 recent entries: sign-ins, user and role changes, credential updates, settings, data-source switches, portfolio edits, paper trades, alert rules and scheduler changes. Each shows who, what and when, never a secret's value.

## Check yourself
? You saved a broker API key yesterday. Can anyone, including an admin, view it now?
- Yes, admins can
+ No: credentials are write-only and never shown again
- Only on My Profile
> Stored secrets show only their name and update date.
? Which role is needed to run a Scanner job?
- Viewer
+ Trader
- Admin only
> Heavy jobs such as scans need at least the trader role.
