import os
import asyncio
import logging
import urllib.request
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException

from github import Github, Auth
from backend.memory.ingest import ingest_repository_memory
from backend.memory.retrieve import retrieve_relevant_memory
from backend.memory.detect import detect_memory_violation, format_violation_report
from backend.memory.pr_analyzer import analyze_pr_diff, build_update_comment
from backend.docs_watcher import run_all_watchers

from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start the universal docs watcher in the background when the server boots."""
    logger.info("🚀 MergeMind Webhook starting — launching Universal Docs Watcher...")
    watcher_task = asyncio.create_task(run_all_watchers())
    yield
    # Graceful shutdown
    logger.info("Shutting down Universal Docs Watcher...")
    watcher_task.cancel()


app = FastAPI(title="MergeMind Webhook", description="Autonomous PR Guardian", lifespan=lifespan)



def _fetch_pr_diff(pr_url: str, token: str) -> str:
    """Fetches the raw unified diff for a PR from the GitHub API."""
    req = urllib.request.Request(
        pr_url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github.v3.diff",
        },
    )
    with urllib.request.urlopen(req) as response:
        return response.read().decode("utf-8")


@app.post("/webhook")
async def github_webhook(request: Request):
    payload = await request.json()

    # ── Guard: only handle pull_request events ────────────────────────────────
    if "pull_request" not in payload:
        return {"status": "ignored", "reason": "Not a pull_request event"}

    action = payload.get("action")
    if action not in ["opened", "synchronize"]:
        return {"status": "ignored", "reason": f"Action '{action}' not processed"}

    repo_full_name = payload["repository"]["full_name"]
    pr_number = payload["pull_request"]["number"]
    pr_url = payload["pull_request"]["url"]

    logger.info(f"Processing PR #{pr_number} in {repo_full_name} (action: {action})")

    token = os.environ.get("GITHUB_TOKEN")
    if not token or token == "your_github_token_here":
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN not configured")

    g = Github(auth=Auth.Token(token))
    repo = g.get_repo(repo_full_name)
    pr = repo.get_pull(pr_number)

    # ── Fetch the diff ────────────────────────────────────────────────────────
    try:
        pr_diff = _fetch_pr_diff(pr_url, token)
    except Exception as e:
        logger.error(f"Failed to fetch PR diff: {e}")
        return {"status": "error", "reason": "Failed to fetch diff"}

    # ── Step 1: Smart doc-awareness analysis ──────────────────────────────────
    analysis = analyze_pr_diff(pr_diff)

    # ── Case A: PR updates BOTH docs and code → intentional rule update ───────
    if analysis.is_intentional_rule_update:
        logger.info(
            f"PR #{pr_number} is an intentional rule update — skipping violation detection."
        )
        # Re-ingest the repo so updated docs are reflected in memory immediately
        try:
            await ingest_repository_memory(repo_full_name)
            logger.info("Memory re-ingested successfully after rule update.")
        except Exception as e:
            logger.warning(f"Re-ingestion after rule update failed: {e}")

        comment = build_update_comment(analysis)
        pr.create_issue_comment(comment)
        return {"status": "intentional_rule_update_acknowledged", "docs": analysis.changed_doc_files}

    # ── Case B: PR is doc-only → refresh memory, no violation check ───────────
    if analysis.is_doc_only_update:
        logger.info(f"PR #{pr_number} is doc-only — refreshing memory.")
        try:
            await ingest_repository_memory(repo_full_name)
        except Exception as e:
            logger.warning(f"Re-ingestion failed: {e}")

        comment = build_update_comment(analysis)
        pr.create_issue_comment(comment)
        return {"status": "doc_update_memory_refreshed", "docs": analysis.changed_doc_files}

    # ── Case C: Rule deletion (lines removed from docs, nothing added) ────────
    if analysis.is_rule_deletion:
        logger.info(f"PR #{pr_number} may be retiring a rule.")
        try:
            await ingest_repository_memory(repo_full_name)
        except Exception as e:
            logger.warning(f"Re-ingestion failed: {e}")

        comment = build_update_comment(analysis)
        pr.create_issue_comment(comment)
        return {"status": "rule_deletion_detected", "docs": analysis.changed_doc_files}

    # ── Case D: Code-only change → run full violation detection ──────────────
    logger.info(f"PR #{pr_number} is code-only — running memory violation detection.")
    memory_chunks = await retrieve_relevant_memory(pr_diff, repo_full_name)
    violation = await detect_memory_violation(pr_diff, memory_chunks)

    if violation:
        report = format_violation_report(violation)
        pr.create_issue_comment(report)
        logger.warning(f"Violation posted to PR #{pr_number}")
        return {"status": "violation_detected_and_commented"}

    logger.info(f"PR #{pr_number} passed all memory checks. ✅")
    return {"status": "clean"}



@app.post("/trigger-ingest")
async def trigger_ingest(request: Request):
    """
    Called by docs_watcher.py when a local .md file change is detected.
    Forces a full memory re-ingestion for the given repo.
    """
    body = await request.json()
    repo_name = body.get("repo_name")
    if not repo_name:
        return {"status": "error", "reason": "repo_name is required"}
    
    logger.info(f"Manual ingest triggered for {repo_name} via docs watcher")
    try:
        num_items = await ingest_repository_memory(repo_name)
        logger.info(f"Re-ingestion complete: {num_items} items processed.")
        return {"status": "success", "repo": repo_name, "items_processed": num_items}
    except Exception as e:
        logger.error(f"Ingest failed: {e}")
        return {"status": "error", "reason": str(e)}


@app.get("/health")
def health_check():
    return {"status": "MergeMind Webhook is running"}



if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
