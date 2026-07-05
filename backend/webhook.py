import os
import asyncio
import logging
import urllib.request
import json
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from github import Github, Auth
from backend.memory.ingest import ingest_repository_memory
from backend.memory.retrieve import retrieve_relevant_memory, _fetch_docs_from_github
from backend.memory.detect import detect_memory_violation, format_violation_report
from backend.memory.pr_analyzer import analyze_pr_diff, build_update_comment
from backend.docs_watcher import run_all_watchers
from backend.memory.ingest import update_memory_state
from backend.memory.cross_repo import retrieve_cross_repo_memory
from backend.pr_chat import chat as pr_chat_manager
import cognee
import datetime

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

def log_pr_session(repo_slug: str, pr_number: int, pr_title: str, status: str, violation=None, diff_excerpt: str = "", affected_files: list = None):
    log_file = "pr_sessions.json"
    sessions = []
    if os.path.exists(log_file):
        with open(log_file, "r") as f:
            try:
                sessions = json.load(f)
            except json.JSONDecodeError:
                pass
                
    # Remove existing entry for this PR if it exists (update status)
    sessions = [s for s in sessions if not (s.get("repo_slug") == repo_slug and s.get("pr_number") == pr_number)]
                
    session_data = {
        "repo_slug": repo_slug,
        "pr_number": pr_number,
        "pr_title": pr_title,
        "status": status,
        "affected_files": affected_files or [],
        "diff_excerpt": diff_excerpt[:1000] if diff_excerpt else "",  # Keep it short
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()
    }
    
    if violation:
        session_data["violation"] = {
            "rule": violation.rule,
            "source": violation.source,
            "explanation": violation.explanation,
            "confidence": violation.confidence
        }
        
    sessions.append(session_data)
    
    with open(log_file, "w") as f:
        json.dump(sessions, f, indent=4)
        
    # Also keep the old violations_log for backward compatibility in the dashboard (if we don't remove it)
    if violation:
        vlog_file = "violations_log.json"
        logs = []
        if os.path.exists(vlog_file):
            with open(vlog_file, "r") as f:
                try:
                    logs = json.load(f)
                except json.JSONDecodeError:
                    pass
        logs.append({
            "repo_slug": repo_slug,
            "pr_number": pr_number,
            "rule": violation.rule,
            "source": violation.source,
            "confidence": violation.confidence,
            "action": status,
            "timestamp": session_data["timestamp"]
        })
        with open(vlog_file, "w") as f:
            json.dump(logs, f, indent=4)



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

async def handle_pr_merged(repo_name: str, pr_data: dict):
    """
    When a PR is merged, extract its content, descriptions, and comments, 
    and add it to the Cognee knowledge graph as a new memory chunk.
    """
    pr_number = pr_data["number"]
    pr_title = pr_data["title"]
    pr_body = pr_data.get("body", "") or ""
    merged_by = pr_data.get("merged_by", {}).get("login", "unknown") if pr_data.get("merged_by") else "unknown"
    merged_at = pr_data.get("merged_at", datetime.datetime.now().isoformat())

    # Fetch comments to capture discussion and override history
    comments_text = ""
    token = os.environ.get("GITHUB_TOKEN")
    if token and token != "your_github_token_here":
        try:
            g = Github(auth=Auth.Token(token))
            repo = g.get_repo(repo_name)
            pr = repo.get_pull(pr_number)
            
            comments = list(pr.get_issue_comments()) + list(pr.get_reviews())
            if comments:
                comments_text = "\n\nComments & Discussion:\n"
                for c in comments:
                    author = c.user.login if c.user else "unknown"
                    body = c.body or ""
                    # Truncate very long comments
                    if len(body) > 300: body = body[:300] + "..."
                    comments_text += f"- {author}: {body}\n"
        except Exception as e:
            logger.warning(f"Could not fetch comments for PR memory ingestion: {e}")

    chunk = (
        f"[Historical PR #{pr_number} - Merged by {merged_by} on {merged_at}]\n"
        f"Title: {pr_title}\n"
        f"Description: {pr_body[:500]}\n"
        f"{comments_text}"
    )

    repo_slug = repo_name.replace("/", "_")
    try:
        # Note: We don't specify dataset_name because our dashboard recall looks at the main default graph
        await cognee.add([chunk])
        await cognee.cognify()
        update_memory_state(repo_slug, last_pr=pr_number)
        logger.info(f"[MergeMind] Auto-ingested merged PR #{pr_number} (with comments) for {repo_name}")
    except Exception as e:
        logger.error(f"[MergeMind] Failed to auto-ingest PR #{pr_number}: {e}")

@app.post("/webhook")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    payload = await request.json()
    background_tasks.add_task(process_webhook_payload, payload)
    return {"status": "processing_in_background"}

async def process_webhook_payload(payload: dict):

    # ── Handle Issue Comments for @mergemind run ──────────────────────────────
    if "issue" in payload and "comment" in payload:
        if "pull_request" in payload["issue"]:
            comment_body = payload["comment"].get("body", "").lower()
            if "/mergemind run" in comment_body or ("@mergemind" in comment_body and "run" in comment_body):
                repo_full_name = payload["repository"]["full_name"]
                pr_number = payload["issue"]["number"]
                logger.info(f"Triggered by comment on PR #{pr_number} in {repo_full_name}")
                
                # Fetch PR to construct a fake pull_request payload
                token = os.environ.get("GITHUB_TOKEN")
                if token and token != "your_github_token_here":
                    try:
                        g = Github(auth=Auth.Token(token))
                        repo = g.get_repo(repo_full_name)
                        pr = repo.get_pull(int(pr_number))
                        
                        # Acknowledge the command with an eyes emoji reaction
                        comment_id = payload["comment"].get("id")
                        if comment_id:
                            try:
                                issue_comment = pr.get_issue_comment(comment_id)
                                issue_comment.create_reaction("eyes")
                            except Exception as e:
                                logger.warning(f"Could not add reaction to comment: {e}")
                                
                        fake_payload = {
                            "action": "opened",
                            "pull_request": {
                                "number": pr.number,
                                "url": pr.url,
                                "title": pr.title,
                            },
                            "repository": {"full_name": repo_full_name},
                            "triggered_by_comment": True
                        }
                        # Re-enter the pipeline with the fake payload
                        return await process_webhook_payload(fake_payload)
                    except Exception as e:
                        logger.error(f"Failed to fetch PR for comment trigger: {e}")
                return {"status": "triggered_but_failed"}
        return {"status": "ignored", "reason": "Not a PR comment or missing trigger"}

    # ── Guard: only handle pull_request events ────────────────────────────────
    if "pull_request" not in payload:
        return {"status": "ignored", "reason": "Not a pull_request or issue_comment event"}

    action = payload.get("action")
    repo_full_name = payload["repository"]["full_name"]
    pr_data = payload["pull_request"]
    
    if action == "closed" and pr_data.get("merged") is True:
        await handle_pr_merged(repo_full_name, pr_data)
        return {"status": "merged_pr_auto_ingested"}

    if action not in ["opened", "synchronize", "reopened"]:
        return {"status": "ignored", "reason": f"Action '{action}' not processed"}

    pr_number = pr_data["number"]
    pr_url = pr_data["url"]
    pr_title = pr_data["title"]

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
    
    # Extract affected files from diff
    affected_files = []
    for line in pr_diff.split('\n'):
        if line.startswith('+++ b/'):
            affected_files.append(line[6:])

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
    
    # ── Cross-Repo memory ──────────────────────────────────────────────────
    cross_repo_chunks = await retrieve_cross_repo_memory(pr_diff, repo_full_name)
    if cross_repo_chunks:
        logger.info(f"Found {len(cross_repo_chunks)} cross-repo memory chunks.")
        memory_chunks.extend(cross_repo_chunks)
        
    violation = await detect_memory_violation(pr_diff, memory_chunks, repo_full_name)

    if violation:
        report = format_violation_report(violation, repo_full_name)
        confidence = violation.confidence.lower()
        
        # 1. Fetch existing PR comments to check for overrides and duplicates
        existing_comments_text = []
        try:
            for comment in pr.get_issue_comments():
                body = comment.body.lower() if comment.body else ""
                existing_comments_text.append(body)
            for review in pr.get_reviews():
                body = review.body.lower() if review.body else ""
                existing_comments_text.append(body)
        except Exception as e:
            logger.warning(f"Could not fetch existing comments for PR #{pr_number}: {e}")

        # 2. Check for human override (False Positive)
        override_phrases = ["false positive", "false-positive", "/override"]
        is_overridden = False
        for txt in existing_comments_text:
            if "mergemind: organizational memory violation detected" in txt or "mergemind warning" in txt:
                continue # Ignore our own bot comments which contain the instructions
            if any(phrase in txt for phrase in override_phrases):
                is_overridden = True
                break

        if is_overridden:
            logger.info(f"PR #{pr_number} violation overridden by user (False Positive). Marking as CLEAN.")
            log_pr_session(
                repo_full_name, pr_number, pr_title, "CLEAN (OVERRIDDEN)", 
                violation, pr_diff, affected_files
            )
            return {"status": "clean_overridden"}

        # 3. Check for duplicates (Spam Protection)
        # If the exact rule has already been reported by us, don't post it again.
        rule_lower = violation.rule.lower()
        is_duplicate = any(rule_lower in txt and "mergemind: organizational memory violation detected" in txt for txt in existing_comments_text)

        def _post_comment(body: str):
            if is_duplicate:
                if payload.get("triggered_by_comment"):
                    logger.info("Violation already reported, but manually triggered. Providing feedback.")
                    feedback = f"🤖 **MergeMind Update:** I re-analyzed this PR. The violation regarding `{violation.rule}` still exists and needs to be resolved."
                    try:
                        pr.create_issue_comment(feedback)
                    except Exception as e:
                        logger.error(f"Failed to post feedback comment: {e}")
                else:
                    logger.info("Violation already reported on GitHub. Skipping to prevent spam.")
                return

            """Try PR review first; fall back to issue comment if token lacks PR write scope."""
            try:
                pr.create_review(body=body, event="REQUEST_CHANGES")
                logger.info("Posted as PR review (REQUEST_CHANGES).")
            except Exception as e:
                err_str = str(e)
                if "403" in err_str or "Forbidden" in err_str or "422" in err_str or "Unprocessable Entity" in err_str:
                    logger.warning(f"PR review blocked (403/422), falling back to issue comment: {e}")
                    try:
                        pr.create_issue_comment(body)
                        logger.info("Posted as issue comment (fallback).")
                    except Exception as inner_e:
                        logger.error(f"Failed to post issue comment as well. Error: {inner_e}")
                else:
                    logger.error(f"Failed to post PR review: {e}")
        
        if confidence == "high":
            _post_comment(report)
            log_pr_session(repo_full_name, pr_number, pr_title, "BLOCKED", violation, pr_diff, affected_files)
            logger.warning(f"Blocking violation posted to PR #{pr_number}")
            return {"status": "violation_detected_and_blocked"}
            
        elif confidence == "medium":
            _post_comment(f"⚠️ **MergeMind Warning (Medium Confidence)**\n\n{report}")
            log_pr_session(repo_full_name, pr_number, pr_title, "WARNED", violation, pr_diff, affected_files)
            logger.warning(f"Warning violation posted to PR #{pr_number}")
            return {"status": "violation_detected_and_warned"}
            
        elif confidence == "low":
            log_pr_session(repo_full_name, pr_number, pr_title, "LOGGED_SILENT", violation, pr_diff, affected_files)
            logger.info(f"Low confidence violation logged for PR #{pr_number} (silent)")
            return {"status": "violation_detected_and_logged_silent"}

    logger.info(f"PR #{pr_number} passed all memory checks. ✅")
    log_pr_session(repo_full_name, pr_number, pr_title, "CLEAN", None, pr_diff, affected_files)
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


@app.post("/api/analyze")
async def analyze_pr_on_demand(request: Request, background_tasks: BackgroundTasks):
    """
    Manually triggers PR violation analysis without needing to close/reopen on GitHub.
    Body: { "repo_slug": "owner/repo", "pr_number": 1 }
    """
    body = await request.json()
    repo_full_name = body.get("repo_slug")
    pr_number = body.get("pr_number")
    
    if not repo_full_name or not pr_number:
        return {"status": "error", "reason": "repo_slug and pr_number are required"}

    token = os.environ.get("GITHUB_TOKEN")
    if not token or token == "your_github_token_here":
        return {"status": "error", "reason": "GITHUB_TOKEN not configured"}

    try:
        g = Github(auth=Auth.Token(token))
        repo = g.get_repo(repo_full_name)
        pr = repo.get_pull(int(pr_number))
        pr_data = {
            "number": pr.number,
            "url": pr.url,
            "title": pr.title,
        }
        # Reuse existing webhook payload processor
        fake_payload = {
            "action": "opened",
            "pull_request": {
                "number": pr.number,
                "url": pr.url,
                "title": pr.title,
            },
            "repository": {"full_name": repo_full_name},
        }
    except Exception as e:
        return {"status": "error", "reason": f"Could not fetch PR: {e}"}

    background_tasks.add_task(process_webhook_payload, fake_payload)
    return {"status": "analysis_started", "repo": repo_full_name, "pr": pr_number}


@app.get("/health")
def health_check():
    return {"status": "MergeMind Webhook is running"}



@app.get("/api/memory/{repo_slug:path}")
async def get_memory(repo_slug: str):
    """Returns memory chunks (GitHub Docs + Cognee) for the dashboard."""
    chunks = []
    
    # 1. Primary rules from GitHub docs
    docs = _fetch_docs_from_github(repo_slug)
    seen = set()
    for doc in docs:
        seen.add(doc)
        chunks.append({
            "text": doc[:200] + "...", 
            "confidence": "high",
            "source": "GitHub Markdown"
        })
        
    # 2. Supplemental context from Cognee
    try:
        results = await cognee.recall("all rules and decisions")
        for r in results:
            text = r.text if hasattr(r, "text") else str(r)
            
            # Simple deduplication: don't add if a very similar chunk is already in GitHub docs
            is_duplicate = False
            for s in seen:
                if text[:100] in s or s[:100] in text:
                    is_duplicate = True
                    break
                    
            if not is_duplicate:
                seen.add(text)
                chunks.append({
                    "text": text,
                    "confidence": "medium",
                    "source": "Cognee Graph"
                })
    except Exception as e:
        logger.warning(f"Cognee dashboard fetch failed: {e}")

    return {"repo": repo_slug, "memory": chunks}

@app.get("/api/violations/{repo_slug:path}")
def get_violations(repo_slug: str):
    """Returns list of caught violations."""
    log_file = "violations_log.json"
    logs = []
    if os.path.exists(log_file):
        with open(log_file, "r") as f:
            try:
                logs = json.load(f)
            except json.JSONDecodeError:
                pass
    repo_logs = [log for log in logs if log.get("repo_slug") == repo_slug]
    # reverse sort by timestamp
    repo_logs.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return {"repo": repo_slug, "violations": repo_logs}

@app.get("/api/health/{repo_slug:path}")
async def get_health(repo_slug: str):
    """Calculates memory health score."""
    memory_resp = await get_memory(repo_slug)
    violations_resp = get_violations(repo_slug)
    
    num_rules = len(memory_resp.get("memory", []))
    num_violations = len(violations_resp.get("violations", []))
    
    score = min(100, max(0, (num_rules * 10) + (num_violations * 15)))
    if num_rules == 0:
        score = 0
        
    return {"repo": repo_slug, "health_score": score, "rules_count": num_rules, "violations_caught": num_violations}

@app.get("/api/prs/{repo_slug:path}")
def get_pr_sessions(repo_slug: str):
    """Returns list of PR sessions, mixing historical webhook runs with current open PRs from GitHub."""
    log_file = "pr_sessions.json"
    sessions = []
    if os.path.exists(log_file):
        with open(log_file, "r") as f:
            try:
                sessions = json.load(f)
            except json.JSONDecodeError:
                pass
    
    repo_sessions = [s for s in sessions if s.get("repo_slug") == repo_slug]
    processed_pr_numbers = {int(s.get("pr_number")) for s in repo_sessions if s.get("pr_number") is not None}
    logger.info(f"DEBUG: Found processed PR numbers: {processed_pr_numbers}")

    # Fetch currently open PRs from GitHub so they show up even if webhook hasn't fired yet
    token = os.environ.get("GITHUB_TOKEN")
    if token and token != "your_github_token_here":
        try:
            g = Github(auth=Auth.Token(token))
            repo = g.get_repo(repo_slug)
            open_prs = repo.get_pulls(state="open")
            for pr in open_prs:
                if pr.number not in processed_pr_numbers:
                    logger.info(f"DEBUG: PR {pr.number} not in processed_pr_numbers. Appending UNANALYZED.")
                    repo_sessions.append({
                        "repo_slug": repo_slug,
                        "pr_number": pr.number,
                        "pr_title": pr.title,
                        "status": "UNANALYZED",
                        "timestamp": pr.created_at.isoformat() if pr.created_at else datetime.datetime.now().isoformat(),
                        "violation": None
                    })
        except Exception as e:
            logger.warning(f"Failed to fetch open PRs from GitHub for {repo_slug}: {e}")

    repo_sessions.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return {"repo": repo_slug, "prs": repo_sessions}

class PRChatRequest(BaseModel):
    repo_slug: str
    pr_number: int
    message: str

WATCHED_REPOS_FILE = "watched_repos.json"

def _load_watched_repos() -> list:
    if os.path.exists(WATCHED_REPOS_FILE):
        with open(WATCHED_REPOS_FILE, "r") as f:
            try:
                return json.load(f).get("repos", [])
            except json.JSONDecodeError:
                pass
    return []

def _save_watched_repos(repos: list):
    with open(WATCHED_REPOS_FILE, "w") as f:
        json.dump({"repos": repos}, f, indent=4)

@app.get("/api/repos")
def get_watched_repos():
    """Returns all watched repositories."""
    repos = _load_watched_repos()
    return {"repos": repos}

class AddRepoRequest(BaseModel):
    slug: str  # format: "owner/repo"

@app.post("/api/repos")
async def add_repo(request: AddRepoRequest):
    """Adds a repository to the watchlist, validates it exists, and ingests its memory."""
    slug = request.slug.strip()
    if not slug or "/" not in slug:
        raise HTTPException(status_code=400, detail="Invalid repo slug. Use format: owner/repo")

    token = os.environ.get("GITHUB_TOKEN")
    if not token or token == "your_github_token_here":
        raise HTTPException(status_code=500, detail="GITHUB_TOKEN not configured")

    # Validate that the repo exists and the token can access it
    try:
        g = Github(auth=Auth.Token(token))
        repo = g.get_repo(slug)
        _ = repo.name  # triggers API call to validate
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Cannot access repo '{slug}'. Check slug format and GitHub token permissions. Error: {str(e)}")

    repos = _load_watched_repos()

    # Prevent duplicates
    if any(r.get("slug") == slug for r in repos):
        return {"status": "already_watching", "slug": slug}

    repos.append({
        "slug": slug,
        "poll_interval_minutes": 15,
        "watch_docs": True,
        "enabled": True
    })
    _save_watched_repos(repos)

    # Kick off memory ingestion in the background
    try:
        await ingest_repository_memory(slug)
        logger.info(f"Initial ingestion complete for new repo: {slug}")
    except Exception as e:
        logger.warning(f"Initial ingestion failed for {slug} (non-fatal): {e}")

    return {"status": "added", "slug": slug}

@app.delete("/api/repos/{repo_slug:path}")
def remove_repo(repo_slug: str):
    """Removes a repository from the watchlist."""
    repos = _load_watched_repos()
    original_count = len(repos)
    repos = [r for r in repos if r.get("slug") != repo_slug]
    if len(repos) == original_count:
        raise HTTPException(status_code=404, detail=f"Repo '{repo_slug}' not found in watchlist")
    _save_watched_repos(repos)
    return {"status": "removed", "slug": repo_slug}

@app.post("/api/reset")

async def reset_system():
    """Wipes all Cognee memory and local session logs."""
    try:
        await cognee.prune.prune_data()
        await cognee.prune.prune_system()
    except Exception as e:
        logger.error(f"Failed to prune cognee: {e}")
        try:
            await cognee.clear()
        except: pass
        
    for file in ["pr_sessions.json", "violations_log.json", "memory_state.json", "watcher_state.json"]:
        path = os.path.join(os.getcwd(), file)
        if os.path.exists(path):
            with open(path, "w") as f:
                json.dump([] if "sessions" in file or "violations" in file else {}, f)
                
    return {"status": "success", "message": "Memory and logs completely wiped."}

@app.post("/api/chat/pr")
async def chat_with_pr(request: PRChatRequest):
    """Conversational endpoint scoped to a specific PR violation."""
    try:
        # Load PR context
        log_file = "pr_sessions.json"
        context = None
        if os.path.exists(log_file):
            with open(log_file, "r") as f:
                try:
                    sessions = json.load(f)
                    for s in sessions:
                        if s.get("repo_slug") == request.repo_slug and s.get("pr_number") == request.pr_number:
                            violation = s.get("violation")
                            if violation:
                                context = {
                                    "rule": violation.get("rule"),
                                    "explanation": violation.get("explanation"),
                                    "affected_files": s.get("affected_files"),
                                    "diff_excerpt": s.get("diff_excerpt")
                                }
                            break
                except json.JSONDecodeError:
                    pass
        
        reply = await pr_chat_manager(request.repo_slug, request.pr_number, request.message, violation_context=context)
        return {"reply": reply}
    except Exception as e:
        logger.error(f"PR Chat API error: {e}")
        return {"reply": f"Sorry, I encountered an error: {str(e)}"}

# Create frontend directory if it doesn't exist
os.makedirs("frontend", exist_ok=True)
app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
