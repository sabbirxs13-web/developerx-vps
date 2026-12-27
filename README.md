# developerx-vps

Flask app deployed on Render as a free web service.

- Build: `pip install -r requirements.txt`
- Start: `python app.py`
- Health check: `/healthz`
- Required env vars on Render: `FLASK_SECRET_KEY`, `ADMIN_SECRET_KEY`
  (optional: `GITHUB_TOKEN`, `GITHUB_REPO`, `OPENROUTER_API_KEY`)
