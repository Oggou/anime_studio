"""One CSV row per job, so cost and history are never guesswork."""
import csv
import datetime as dt
import os
from collections import defaultdict

FIELDS = ["time", "project", "shot", "kind", "engine", "model", "settings",
          "credits", "seconds", "status", "output", "job_id", "note"]
# "submitted" rows are paid jobs whose result has not been fetched yet; they count
# as spent until they finish. Refused or failed jobs are refunded, so they don't.
COUNTED = ("ok", "submitted")


def record(ws, **row):
    row.setdefault("time", dt.datetime.now().isoformat(timespec="seconds"))
    new = not ws.ledger.exists()
    with ws.ledger.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in FIELDS})


def update(ws, job_id, **fields):
    """Change the row of a submitted job once it finishes. Returns True if found."""
    all_rows = rows(ws)
    hit = False
    for r in all_rows:
        if job_id and r.get("job_id") == job_id:
            r.update({k: v for k, v in fields.items() if k in FIELDS})
            hit = True
    if hit:
        tmp = ws.ledger.with_suffix(".csv.tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(all_rows)
        os.replace(tmp, ws.ledger)
    return hit


def pending(ws):
    return [r for r in rows(ws) if r["status"] == "submitted" and r.get("job_id")]


def rows(ws):
    if not ws.ledger.exists():
        return []
    with ws.ledger.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _credits(r):
    try:
        return float(r.get("credits") or 0)
    except ValueError:
        return 0.0


def spent(ws, project=None):
    return sum(_credits(r) for r in rows(ws)
               if r["status"] in COUNTED and (project is None or r["project"] == project))


def summary(ws):
    by = defaultdict(lambda: {"credits": 0.0, "images": 0, "videos": 0, "failed": 0})
    for r in rows(ws):
        s = by[r["project"] or "-"]
        if r["status"] not in COUNTED:
            s["failed"] += 1
            continue
        s["credits"] += _credits(r)
        if r["kind"] == "image":
            s["images"] += 1
        elif r["kind"] == "video":
            s["videos"] += 1
    return dict(by)
