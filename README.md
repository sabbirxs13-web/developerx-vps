---
title: Developer X VPS Panel
emoji: 🖥️
colorFrom: blue
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# Developer X — VPS Panel

Multi-user Python + Node.js bot hosting panel (Flask).

## Features

- Multi-user login (GitHub-backed user database)
- **Python + Node.js** bot runner (start / stop / restart, auto-restart on boot)
- Per-user `pip install` (`lib_env`) and `npm install` (`node_modules`)
- Real file manager — size, modified date, zip/unzip, upload/download, code editor
- Desktop-style terminal (xterm.js)
- Process manager UI (PID, uptime, live logs)
- AI code-fixer assistant (OpenRouter)
- GitHub auto backup & sync
- Admin panel (add/ban/remove users, notifications)

## Required Secrets (HuggingFace Spaces → Settings → Secrets)

| Variable | Description |
|---|---|
| `GITHUB_TOKEN` | GitHub personal access token (repo write permission) |
| `GITHUB_REPO` | e.g. `yourusername/yourrepo` — `users.json` + `users/` এখানে backup হয় |
| `ADMIN_SECRET_KEY` | Admin panel key (`/sendnotification`, `/remove_user` etc.) |
| `OPENROUTER_API_KEY` | (optional) AI agent feature |
| `FLASK_SECRET_KEY` | (optional) session encryption key |

## Deploy

Full step-by-step guide (Bangla): see [deploy-guide.md](deploy-guide.md)

Short version:

1. Create a Space → SDK: **Docker**
2. Push these files to the Space repo
3. Add the secrets above in Space Settings
4. Done — app runs on `https://<your-space>.hf.space`

## Notes

- Free (CPU Basic) Spaces sleep after ~48h inactivity — visitors wake it up.
- **Built-in keep-alive**: when deployed on HF, the app auto-pings its own URL
  every 5 minutes, so the Space never goes inactive and bots keep running 24/7.
  (External pinger like UptimeRobot works too — see deploy-guide.md.)
- Runtime-written files (e.g. `users/` folder) are **not persistent** on Spaces,
  but this app auto-syncs from GitHub on every boot, so data survives restarts.
- Only outbound ports 80/443/8080 are open — GitHub API and OpenRouter work fine.
