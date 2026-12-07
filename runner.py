"""Relay runner for booked Grocery Bot ranked games.

The bot code and bookings live in a private repo, checked out to ./bot by the workflow.
Each run:
  1. finds the next booked slot ("YYYY-MM-DD HH:MM", Europe/Oslo) in bot/bookings.txt;
  2. if its check-in is far away: waits up to RELAY_MAX, then asks for the next run (relay);
  3. if it is near: waits for check-in, plays it with `grocerybot ranked`, saves the game log
     to the private repo, waits until the slot has started, then asks for the next run;
  4. no booked slot left: stops (no next run).
"Ask for the next run" = write next_run=yes to $GITHUB_OUTPUT; the workflow dispatches itself.
Dry run: python runner.py --dry "2026-12-07 16:00" prints the decision for that clock time.
"""
import os, sys, time, gzip, shutil, subprocess, datetime as dt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class _Oslo(dt.tzinfo):
    """Fallback when the system has no tz database: CET/CEST with the EU summer-time rule."""

    @staticmethod
    def _last_sunday(year, month):
        d = dt.datetime(year, month + 1, 1) - dt.timedelta(days=1)
        return d - dt.timedelta(days=(d.weekday() + 1) % 7)

    def utcoffset(self, d):
        return dt.timedelta(hours=1) + self.dst(d)

    def dst(self, d):
        if d is None:
            return dt.timedelta(0)
        naive = d.replace(tzinfo=None)
        on = self._last_sunday(naive.year, 3).replace(hour=2)
        off = self._last_sunday(naive.year, 10).replace(hour=3)
        return dt.timedelta(hours=1) if on <= naive < off else dt.timedelta(0)

    def tzname(self, d):
        return "CEST" if self.dst(d) else "CET"


try:
    OSLO = ZoneInfo("Europe/Oslo")
except ZoneInfoNotFoundError:
    OSLO = _Oslo()
CHECKIN_BEFORE = dt.timedelta(minutes=15)   # check-in opens 15 min before the slot
LEAD = dt.timedelta(minutes=8)              # start the client this long before check-in opens
PLAY_WINDOW = dt.timedelta(hours=4)         # play the slot in this run if its start is this close
RELAY_MAX = dt.timedelta(hours=5)           # longest wait in one run before handing over
BOT = os.path.abspath("bot")


def booked(now):
    try:
        lines = open(os.path.join(BOT, "bookings.txt"), encoding="utf8").read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            t = dt.datetime.strptime(line, "%Y-%m-%d %H:%M").replace(tzinfo=OSLO)
        except ValueError:
            print(f"Ignoring bad booking line: {line!r}")
            continue
        if t > now + dt.timedelta(minutes=2):  # still possible to check in
            out.append(t)
    return sorted(out)


def plan(now):
    """('stop'|'relay'|'play', slot, seconds to sleep first)."""
    slots = booked(now)
    if not slots:
        return "stop", None, 0
    slot = slots[0]
    start_client = slot - CHECKIN_BEFORE - LEAD
    if slot - now > PLAY_WINDOW:
        wait = min(RELAY_MAX, slot - PLAY_WINDOW + dt.timedelta(minutes=5) - now)
        return "relay", slot, max(0, wait.total_seconds())
    return "play", slot, max(0, (start_client - now).total_seconds())


def say_next():
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write("next_run=yes\n")
    print("Next run requested.")


def save_log(slot):
    src = os.path.join(BOT, "gamelog.jsonl")
    if not os.path.exists(src) or os.path.getsize(src) == 0:
        print("No game log written.")
        return
    name = slot.strftime("%Y-%m-%d_%H%M") + ".jsonl.gz"
    os.makedirs(os.path.join(BOT, "dev", "logs"), exist_ok=True)
    dst = os.path.join(BOT, "dev", "logs", name)
    with open(src, "rb") as fi, gzip.open(dst, "wb") as fo:
        shutil.copyfileobj(fi, fo)
    os.remove(src)
    for cmd in (["git", "add", dst],
                ["git", "-c", "user.name=gb-runner", "-c", "user.email=gb-runner@users.noreply.github.com",
                 "commit", "-q", "-m", f"Game log {name}"],
                ["git", "pull", "-q", "--rebase"],
                ["git", "push", "-q"]):
        r = subprocess.run(cmd, cwd=BOT)
        if r.returncode:
            print(f"Saving the log failed at: {' '.join(cmd[:2])}")
            return
    print(f"Game log saved to the private repo: dev/logs/{name}")


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--dry":
        now = dt.datetime.strptime(sys.argv[2], "%Y-%m-%d %H:%M").replace(tzinfo=OSLO)
        print(plan(now))
        return
    now = dt.datetime.now(OSLO)
    kind, slot, wait = plan(now)
    print(f"Now {now:%Y-%m-%d %H:%M} Oslo. Next booked slot: {slot:%Y-%m-%d %H:%M}" if slot else
          f"Now {now:%Y-%m-%d %H:%M} Oslo. No booked slot left: the chain stops here.")
    if kind == "stop":
        return
    if kind == "relay":
        print(f"Slot is far away: waiting {wait / 60:.0f} min, then handing over to a new run.")
        time.sleep(wait)
        say_next()
        return
    print(f"Waiting {wait / 60:.0f} min until check-in, then playing.")
    time.sleep(wait)
    env = dict(os.environ, GB_LOG=os.path.join(BOT, "gamelog.jsonl"))
    try:
        r = subprocess.run(["grocerybot", "ranked"], cwd=BOT, env=env, timeout=150 * 60)
        print(f"grocerybot ranked exited with code {r.returncode}")
    except subprocess.TimeoutExpired:
        print("grocerybot ranked timed out after 150 min")
    save_log(slot)
    # never look at the same slot twice: hand over only once it has started
    rest = (slot + dt.timedelta(minutes=1) - dt.datetime.now(OSLO)).total_seconds()
    if rest > 0:
        time.sleep(rest)
    say_next()


if __name__ == "__main__":
    main()
