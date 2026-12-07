# gb-runner

Starts booked Grocery Bot ranked games from GitHub Actions. The bot itself and the bookings live in a
private repo; this repo only holds the relay workflow (`.github/workflows/runner.yml`) and `runner.py`.

Start: Actions → Ranked relay → Run workflow (once). Each run waits, plays the next booked slot, or
hands over to a new run; the chain stops when no booked slot is left.

Secrets: `GROCERYBOT_API_KEY`, `BOT_REPO_TOKEN` (fine-grained token, private bot repo only,
Contents: read and write — write is used to save game logs there).
