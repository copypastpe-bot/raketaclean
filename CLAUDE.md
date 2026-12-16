# CLAUDE

Общие правила живут в глобальном `~/.claude/CLAUDE.md` и грузятся программой сами. Здесь только то, что касается этого проекта.

Read this before working in the repository.

## Layout

One repository, two bots, two systemd services on the same VPS.

- Repository root — the **worker bot** (`bot.py`): orders, loyalty, payroll, cashflow,
  notifications, admin flows, the amoCRM exchange and client messaging.
  Service `telegram-bot.service`, deployed to `/opt/telegram-bot`.
- `raketa-admin-bot/` — the **admin bot**, owner-only, its own code and its own tests.
  Service `raketa-admin-bot.service`, deployed to `/opt/raketa-admin-bot/app`.

The two share the database (`clients_db`) and the amoCRM account, nothing else.
Rules in this root file are common to the whole repository; `raketa-admin-bot/CLAUDE.md`
holds the admin bot's own rules. **Read the `CLAUDE.md` of the folder you are changing.**

## Goal

Maintain the internal cleaning-company Telegram bot without destabilizing the currently working order, loyalty, payroll, cashflow, notification, and admin flows. The next strategic direction is Google Calendar integration.

## Read Order

Infra map (canonical, token-light): /Users/evgenijpastusenko/Projects/agent1/docs/INFRA_MAP_LITE.yaml

Always, whichever bot you touch:

1. `./AGENT_STATE.md`
2. `./TODO.md`: sections «Ждёт решения владельца» and «Сейчас»
3. top 5 entries in `./SESSION_LOG.md`
4. decision headings: `grep '^## Р-' DECISIONS.md`

Journal files, reports and archives — only by link.

Context lives in this repository: `./AGENT_STATE.md`, `./TODO.md`, `./DECISIONS.md`, `./SESSION_LOG.md`, archives `./TODO_archive.md` and `./SESSION_LOG_archive.md`, task journal `docs/journal/`, subagent reports `docs/reports/`. No copies in agent1.

Worker bot (repository root):

5. `project.md`
6. `technical_task_google_calendar_integration.md`
7. `README.md`
8. `bot.py`
9. `docs/notification_rules.json`
10. `notifications/`
11. `crm/wahelp_service.py`

Admin bot (`raketa-admin-bot/`):

5. `raketa-admin-bot/CLAUDE.md`
6. `raketa-admin-bot/docs/plans/2026-08-24-amo-sync-design.md` (approved design)
7. current implementation plan in `raketa-admin-bot/docs/plans/`
8. recon facts: `docs/recon/` (00-summary, 06-matching-metrics)

## Related Projects

`smm-autopost` (`~/Projects/smm-autopost`) — third project, created 2026-08-29: auto-posting
of media from cleaning jobs to social networks. Different server (Contabo), no shared data
with these bots. Context: in its own repository (since 2026-09-29).

## Key Sources

Worker bot (root):

- `bot.py`
- `project.md`
- `README.md`
- `notifications/`
- `docs/notification_rules.json`
- `crm/`
- `app/migrations/`
- `scripts/`
- `technical_task_google_calendar_integration.md`

Admin bot (`raketa-admin-bot/`):

- `raketa-admin-bot/docs/plans/2026-08-24-amo-sync-design.md` — approved v1 design, owner decisions 1-10
- `docs/recon/` — recon reports (amo structure, matching metrics, processes)
- `notifications/amocrm_api.py` — reference amo API client to port
- `bot.py`, `normalize_phone_for_db()` — canonical phone normalization to port
- `docs/analytics_deploy.md` — deploy pattern to follow

## Hard Rules (project-specific)

These bind the admin bot (`raketa-admin-bot/`):

- NEVER write to the worker bot's tables (schema `public` of the shared DB): read-only. All own state lives in a dedicated schema.
- All amoCRM writes go through the dedicated write-scoped integration, never through the worker bot's read-only token.
- Every feature has its own kill switch; default off until owner enables.
- PII (client phones, names, addresses) never goes into git; mask phones to last 4 digits **in logs** (`adminbot.phone.mask`).
- Messages to the owner show the **full phone and the order date** (`adminbot.phone.for_owner`): the bot is private, he is its only recipient, and he needs to reach the client without opening CRM. Owner's decision 2026-08-26 — do not "restore" masking there.

The first rule is also enforced technically: the `adminbot` Postgres role has `SELECT` only
on schema `public` (since 2026-08-26).

## Working Rules

- Treat `bot.py` as the main runtime source unless a refactor clearly changes the entrypoint.
- Keep notification behavior consistent across `notifications/` code and `docs/notification_rules.json`.
- Check migration impact before changing order, bonus, or payroll-related data flows.
- Record environment-sensitive changes clearly because webhook and token settings matter to runtime behavior.
- This is an old repository: verify whether a directory is still live before editing it.

## Project Rules (2026-09-10)

This project (Rules 4.2):

- Splitting `bot.py` into modules is discussed separately as a project decision; do not start it on your own.

Files longer than 500 lines and their function maps:

- `bot.py` (14971 lines) -> `bot.py.map.md`
- `raketa-admin-bot/adminbot/main.py` (1568 lines) -> `raketa-admin-bot/adminbot/main.py.map.md`
- `raketa-admin-bot/adminbot/db.py` (1879 lines) -> `raketa-admin-bot/adminbot/db.py.map.md`
- `raketa-admin-bot/adminbot/gcal/engine.py` (1187 lines) -> `raketa-admin-bot/adminbot/gcal/engine.py.map.md`
- `raketa-admin-bot/adminbot/sync/engine.py` (772 lines) -> `raketa-admin-bot/adminbot/sync/engine.py.map.md`
- `raketa-admin-bot/adminbot/tg/bot.py` (709 lines) -> `raketa-admin-bot/adminbot/tg/bot.py.map.md`
- `raketa-admin-bot/adminbot/tg/cards.py` (690 lines) -> `raketa-admin-bot/adminbot/tg/cards.py.map.md`
- `cleaning/handlers.py` (2083 lines) -> `cleaning/handlers.py.map.md`
- `raketa-notify/notifyd/db.py` (550 lines) -> `raketa-notify/notifyd/db.py.map.md`
- `notifications/client_messaging.py` (628 lines) -> `notifications/client_messaging.py.map.md`
- `notifications/outbox.py` (803 lines) -> `notifications/outbox.py.map.md`
- `raketa-admin-bot/adminbot/autocall/engine.py` (672 lines) -> `raketa-admin-bot/adminbot/autocall/engine.py.map.md`
- `raketa-admin-bot/adminbot/autocall/pbx.py` (584 lines) -> `raketa-admin-bot/adminbot/autocall/pbx.py.map.md`
- `raketa-admin-bot/adminbot/amo/client.py` (503 lines) -> `raketa-admin-bot/adminbot/amo/client.py.map.md`
- `raketa-admin-bot/adminbot/leadcall/store.py` (560 lines) -> `raketa-admin-bot/adminbot/leadcall/store.py.map.md`
- `crm/wahelp_dispatcher.py` (1223 lines) -> `crm/wahelp_dispatcher.py.map.md`

## Server work (owner decision 2026-09-21)

The coordinator works on `admin@91.200.150.68` directly: reads journals and service
state, inspects the database, restarts `raketa-notify.service`, and performs the
staged rollout steps of that service. Two bots serving live clients run on the same
host, so:

- **Secrets stay with the owner.** Tokens, passwords and connection strings are
  never searched for, printed or typed by the agent. Every `.env` on the server is
  edited by the owner. To check that a value is filled in, count it without printing
  it (`grep -cE '^NAME=.+' file`), never `cat` the file.
- **`telegram-bot.service` and `raketa-admin-bot.service` are not restarted without
  the owner's word** — they take live orders. `raketa-notify.service` may be
  restarted freely while it is still switched off.
- **Migrations, permission changes, deletions and anything else hard to undo** are
  done only on an explicit go-ahead, and the plan is stated first.
- Output is still trimmed to the useful part; repeated work becomes a script.
- Step-by-step diagnosis on this server from the main session is allowed (owner decision
  2026-09-21); long or repeated work still goes into a script run once. `ssh` to the bots'
  server is allowed; `scp` and `rsync` stay a question for the owner.
- Switches: on/off flags live in `switches.env` next to `.env`, owned by `admin` and
  editable without sudo; systemd reads both, switches last, so the switch file wins.

## Deploy Rules

- If the task affects prod runtime, verify the relevant runbook in `project.md`, `scripts/`, or other project docs before deployment.

Two services, two runbooks — they are not interchangeable:

- Worker bot: `docs/deploy.md`. Branch `main`, `git pull --ff-only origin main` in
  `/opt/telegram-bot`, restart `telegram-bot.service`.
- Admin bot: `raketa-admin-bot/docs/deploy.md` §9. Two steps: `rsync` from
  `~/Projects/raketaclean/raketa-admin-bot/` to `/home/admin/raketa-admin-bot/`, then
  `sudo raketa-admin-bot-update`. A bare `update` without the `rsync` brings up the old version.
