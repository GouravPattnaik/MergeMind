from datetime import datetime, timezone
import json
from pathlib import Path
import os

FRESHNESS_DB = Path("rule_freshness.json")

def _load_db() -> dict:
    if FRESHNESS_DB.exists():
        with open(FRESHNESS_DB, "r") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                pass
    return {}

def _save_db(db: dict):
    with open(FRESHNESS_DB, "w") as f:
        json.dump(db, f, indent=2)

def register_rule(repo_slug: str, source: str):
    """Called when a rule is first ingested. Sets initial freshness."""
    db = _load_db()
    # using source as rule_id for simplicity since we don't have explicit rule ids yet
    key = f"{repo_slug}::{source}"
    if key not in db:
        db[key] = {
            "source": source,
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "last_triggered_at": None,
            "trigger_count": 0,
        }
        _save_db(db)

def touch_rule(repo_slug: str, source: str):
    """Called when a rule triggers a violation. Resets freshness clock."""
    db = _load_db()
    key = f"{repo_slug}::{source}"
    if key in db:
        db[key]["last_triggered_at"] = datetime.now(timezone.utc).isoformat()
        db[key]["trigger_count"] += 1
        _save_db(db)

def get_freshness_score(repo_slug: str, source: str) -> int:
    """
    Returns freshness score 0-100.
    Decays based on weeks since last_triggered_at (or ingested_at if never triggered).
    """
    db = _load_db()
    key = f"{repo_slug}::{source}"
    if key not in db:
        return 100  # Unknown rule = assume fresh

    entry = db[key]
    ref_date_str = entry["last_triggered_at"] or entry["ingested_at"]
    ref_date = datetime.fromisoformat(ref_date_str)
    weeks_elapsed = (datetime.now(timezone.utc) - ref_date).days / 7
    score = max(0, round(100 - (weeks_elapsed * 1.4)))
    return score

def get_stale_rules(repo_slug: str, threshold: int = 30) -> list[dict]:
    """Return all rules for a repo below the freshness threshold."""
    db = _load_db()
    stale = []
    for key, entry in db.items():
        if key.startswith(f"{repo_slug}::"):
            source = key.split("::", 1)[1]
            score = get_freshness_score(repo_slug, source)
            if score < threshold:
                stale.append({
                    "source": entry["source"],
                    "freshness_score": score,
                    "last_triggered_at": entry["last_triggered_at"],
                    "trigger_count": entry["trigger_count"],
                    "status": "Likely Obsolete" if score < 10 else "Possibly Stale",
                })
    return sorted(stale, key=lambda x: x["freshness_score"])
