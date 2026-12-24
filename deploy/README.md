# Background services

## The local site

`ps-checklist.service` runs `preview.py` and the local database. It is defined with the
other services of this machine in `/srv/workspace/services`, which also publishes it at
http://localhost:8881. After changing backend code, restart it:

```bash
sudo systemctl restart ps-checklist
```

The Supabase containers listen on loopback only. Do not forward ports 54321 or 54322.

## Daily backup

`systemd/ps-checklist-backup.timer` runs `scripts/backup_local.py` around 03:15, or at the
next login if the machine was off. Install it once per host:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/ps-checklist-backup.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ps-checklist-backup.timer
systemctl --user list-timers ps-checklist-backup.timer
```

It saves the local database, notes, admin queue, configuration and archived files in
`~/.local/share/ps-checklist/backups` and keeps the latest 14 snapshots. The database
containers must be running. Never serve or share that folder: it contains account data
and keys.

These copies are on the same disk as the live data. They cover mistakes, not disk failure,
and they do not include the Markdown corpus.

## The hosted crawler

`systemd/ps-checklist-crawler.service` fetches data for the hosted site. The
[setup guide](../docs/guides/setup.md) explains when to install it.
