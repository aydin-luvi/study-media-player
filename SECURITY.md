# Security

## Reporting a security problem

Please do **not** open a public issue for a security problem. Report it privately instead:
on this repository's page, open the **Security** tab and choose **Report a vulnerability**.
Only the maintainer can read the report.

Helpful to include:

- what the problem is and what someone could do with it;
- the steps to reproduce it, with a small example file if one is needed (a made-up course or
  backup, never your own study library);
- your operating system and the player's version (*Help → About*).

This is a project maintained in free time, so there is no fixed response time, but every report
is read and answered.

## Supported versions

Fixes go into the newest version on the `main` branch.

## What is in scope

Study Media Player works offline: it has no accounts and sends nothing over the network. The
parts where security matters most are the files it reads and writes:

- lesson files and folders it opens, and the pictures in notes and notebooks;
- backups it restores (`.zip` and `.db`);
- exports you may share with others (HTML, Markdown, JSON, `.odt`, flash cards);
- on Windows, the Start menu shortcuts and the "Open with" entries it adds.

A backup decides what the player shows and exports. The player checks every backup before
restoring it, but restore only backups that you made yourself.

Problems in the programs the player is built on (VLC / LibVLC, Qt, PyQt6, FFmpeg, SQLite) are
best reported to those projects; if the player uses one of them in an unsafe way, report it here.
