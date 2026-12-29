# Contributing to ChronoVideo

Thanks for contributing! Please keep changes focused, tested, and honest about what runs offline vs. with API keys.

## Local Setup

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp backend/.env.example backend/.env
python run.py
```

## Quality Checks

Run these before opening a pull request:

```bash
ruff check backend tests run.py
pytest -v
node --check frontend/app.js
```

## Guidelines

- Never commit `.env` files, API keys, local paths, or large `.mp4`/`.mp3` test recordings.
- Keep `backend/app/services/*` free of OS-specific binaries (such as `curl.exe`).
- Keep tests independent of live internet or paid LLM keys (mock external calls).
- Use conventional commit prefixes (`feat:`, `fix:`, `refactor:`, `security:`, `docs:`, `test:`, `chore:`).
