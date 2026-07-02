"""
backend/docs_watcher.py — MergeMind Universal Documentation Watcher

Architecture note
-----------------
This watcher belongs in MergeMind, NOT in the target repositories.
Target repos are completely unaware of MergeMind.

How it works
------------
1. Reads `watched_repos.json` from the project root (list of GitHub slugs to monitor).
2. For each repo, polls the GitHub Commits API on the configured interval.
3. If any new commit since last check touches a `.md` file in a docs* directory or
   a key architectural file (README, ARCHITECTURE, ADR, DECISION), it triggers
   re-ingestion into the Cognee knowledge graph for that repo.
4. Each repo tracks its own last-checked timestamp independently.

Benefits vs. a watcher inside the target repo
----------------------------------------------
- Target repos have ZERO knowledge of MergeMind.
- Works for any GitHub repo you can read — you don't own or deploy to it.
- One place to manage all watched repos: `watched_repos.json`.
- Polls GitHub remotely — no local clone required.

Usage
-----
Run standalone:
    python -m backend.docs_watcher

Or add it to the FastAPI startup event in webhook.py:
    asyncio.create_task(run_all_watchers())
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from github import Github, Auth

from backend.memory.ingest import ingest_repository_memory

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [docs_watcher] %(levelname)s — %(message)s")
logger = logging.getLogger(__name__)

# ── Config paths ────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).parent.parent   # d:\MergeMind
WATCHED_REPOS_FILE = _ROOT / "watched_repos.json"
WATCHER_STATE_FILE = _ROOT / "watcher_state.json"

# File patterns that count as "documentation"
_DOC_FILENAME_KEYWORDS = ("architecture", "adr", "decision", "readme")
_DOC_FOLDER_PREFIX = "docs"

# ── State helpers ────────────────────────────────────────────────────────────────

def _load_watcher_state() -> dict:
    if WATCHER_STATE_FILE.exists():
        return json.loads(WATCHER_STATE_FILE.read_text())
    return {}

def _save_watcher_state(state: dict):
    WATCHER_STATE_FILE.write_text(json.dumps(state, indent=4))

def _get_last_checked(state: dict, repo_slug: str) -> datetime:
    if repo_slug in state:
        return datetime.fromisoformat(state[repo_slug])
    # Default: start watching from now (don't re-process all history on first run)
    return datetime.now(timezone.utc)

def _set_last_checked(state: dict, repo_slug: str, dt: datetime):
    state[repo_slug] = dt.isoformat()

# ── Doc-file detection ───────────────────────────────────────────────────────────

def _is_doc_file(path: str) -> bool:
    """Returns True if the file path looks like important documentation."""
    path_lower = path.lower()
    filename = path_lower.split("/")[-1]
    in_docs_folder = any(part.startswith(_DOC_FOLDER_PREFIX) for part in path_lower.split("/"))
    matches_keywords = any(kw in filename for kw in _DOC_FILENAME_KEYWORDS)
    return path_lower.endswith(".md") and (in_docs_folder or matches_keywords)

# ── Per-repo polling coroutine ───────────────────────────────────────────────────

async def watch_repo(repo_config: dict, github_client: Github):
    """
    Polls a single GitHub repo on its configured interval and triggers
    re-ingestion if any documentation files have changed.
    """
    slug = repo_config["slug"]
    interval_seconds = repo_config.get("poll_interval_minutes", 15) * 60
    enabled = repo_config.get("enabled", True)

    if not enabled:
        logger.info(f"[{slug}] Watcher disabled — skipping.")
        return

    logger.info(f"[{slug}] Watcher started (polling every {interval_seconds // 60}m)")

    while True:
        try:
            state = _load_watcher_state()
            last_checked = _get_last_checked(state, slug)
            now = datetime.now(timezone.utc)

            repo = github_client.get_repo(slug)
            commits = repo.get_commits(since=last_checked)
            doc_changed = False
            changed_files = []

            for commit in commits:
                for file in commit.files:
                    if _is_doc_file(file.filename):
                        doc_changed = True
                        changed_files.append(file.filename)

            if doc_changed:
                unique_files = list(set(changed_files))
                logger.info(
                    f"[{slug}] Doc changes detected in: {unique_files}. "
                    f"Triggering memory re-ingestion..."
                )
                try:
                    num_items = await ingest_repository_memory(slug)
                    logger.info(f"[{slug}] ✅ Re-ingested {num_items} items into Cognee.")
                except Exception as e:
                    logger.error(f"[{slug}] Re-ingestion failed: {e}")
            else:
                logger.debug(f"[{slug}] No doc changes since {last_checked.isoformat()}. Memory is up to date.")

            # Update the last-checked timestamp
            _set_last_checked(state, slug, now)
            _save_watcher_state(state)

        except Exception as e:
            logger.error(f"[{slug}] Unexpected polling error: {e}")

        await asyncio.sleep(interval_seconds)

# ── Main entrypoint ──────────────────────────────────────────────────────────────

async def run_all_watchers():
    """
    Reads watched_repos.json and starts an async watcher task per repo.
    Call this from webhook.py's startup event, or run this file directly.
    """
    token = os.environ.get("GITHUB_TOKEN")
    if not token or token == "your_github_token_here":
        logger.error("GITHUB_TOKEN is not configured. Cannot start docs watcher.")
        return

    if not WATCHED_REPOS_FILE.exists():
        logger.error(f"watched_repos.json not found at {WATCHED_REPOS_FILE}. Cannot start watcher.")
        return

    config = json.loads(WATCHED_REPOS_FILE.read_text())
    repos = config.get("repos", [])

    if not repos:
        logger.warning("No repos configured in watched_repos.json.")
        return

    g = Github(auth=Auth.Token(token))
    logger.info(f"🔍 MergeMind Universal Docs Watcher starting for {len(repos)} repo(s)...")

    # Launch all repo watchers concurrently
    tasks = [asyncio.create_task(watch_repo(r, g)) for r in repos]
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(run_all_watchers())
