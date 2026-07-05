import os
import json
import logging
from datetime import datetime, timezone
import asyncio
from typing import List

from github import Github, Auth
from github.Repository import Repository
import cognee
from backend.memory.freshness import register_rule

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

MEMORY_STATE_FILE = "memory_state.json"

def get_last_ingested_time(repo_slug: str) -> datetime:
    """Gets the timestamp of the last successful ingestion for the repo."""
    if os.path.exists(MEMORY_STATE_FILE):
        with open(MEMORY_STATE_FILE, "r") as f:
            state = json.load(f)
            if repo_slug in state:
                return datetime.fromisoformat(state[repo_slug])
    # Default to year 2000 if never ingested
    return datetime(2000, 1, 1, tzinfo=timezone.utc)

def set_last_ingested_time(repo_slug: str, dt: datetime):
    """Saves the timestamp of the ingestion for the repo."""
    state = {}
    if os.path.exists(MEMORY_STATE_FILE):
        with open(MEMORY_STATE_FILE, "r") as f:
            state = json.load(f)
    
    # Keep it simple for hackathon, just overwrite with the timestamp string for now
    state[repo_slug] = dt.isoformat()
    with open(MEMORY_STATE_FILE, "w") as f:
        json.dump(state, f, indent=4)

def update_memory_state(repo_slug: str, **kwargs):
    """Updates memory state with arbitrary key-value pairs (e.g. last_pr)."""
    state = {}
    if os.path.exists(MEMORY_STATE_FILE):
        with open(MEMORY_STATE_FILE, "r") as f:
            try:
                state = json.load(f)
            except json.JSONDecodeError:
                pass
    
    if repo_slug not in state or not isinstance(state[repo_slug], dict):
        # Upgrade string timestamp to dict if needed
        old_val = state.get(repo_slug)
        state[repo_slug] = {}
        if isinstance(old_val, str):
            state[repo_slug]["last_ingested_at"] = old_val

    state[repo_slug].update(kwargs)
    with open(MEMORY_STATE_FILE, "w") as f:
        json.dump(state, f, indent=4)

def format_issue(issue) -> str:
    """Formats a GitHub issue and its comments into a semantic string."""
    parts = [f"[Issue #{issue.number} - {issue.state}] {issue.title}"]
    if issue.body:
        parts.append(f"Description: {issue.body}")
    
    comments = issue.get_comments()
    for c in comments:
        parts.append(f"Comment by {c.user.login}: {c.body}")
        
    return "\n".join(parts)

def format_pr(pr) -> str:
    """Formats a GitHub PR and its reviews/comments into a semantic string."""
    status = "Merged" if pr.merged else pr.state.capitalize()
    parts = [f"[PR #{pr.number} - {status}] {pr.title}"]
    if pr.body:
        parts.append(f"Description: {pr.body}")
        
    # Get general issue comments on the PR
    comments = pr.get_issue_comments()
    for c in comments:
        parts.append(f"Comment by {c.user.login}: {c.body}")
        
    # Get code review comments
    review_comments = pr.get_reviews()
    for r in review_comments:
        if r.body:
            parts.append(f"Review by {r.user.login} ({r.state}): {r.body}")
            
    return "\n".join(parts)

def fetch_markdown_docs(repo: Repository) -> List[str]:
    """Fetches key architectural docs and any markdown in docs* directories."""
    docs = []
    try:
        # Use git tree for fast recursive traversal
        tree = repo.get_git_tree(repo.default_branch, recursive=True)
        for element in tree.tree:
            if element.type == "blob" and element.path.lower().endswith(".md"):
                path_lower = element.path.lower()
                # Check if file is in any folder starting with "docs"
                in_docs_folder = any(part.startswith("docs") for part in path_lower.split("/"))
                
                # Check if filename contains key architectural terms
                filename = path_lower.split("/")[-1]
                matches_key_terms = any(term in filename for term in ["architecture", "adr", "decision", "readme"])
                
                if in_docs_folder or matches_key_terms:
                    try:
                        content_file = repo.get_contents(element.path)
                        file_content = content_file.decoded_content.decode('utf-8')
                        docs.append(f"[Document: {element.path}]\n{file_content}")
                    except Exception as fe:
                        logger.warning(f"Could not read {element.path}: {fe}")
    except Exception as e:
        logger.error(f"Error traversing git tree for docs: {e}")
    return docs

async def ingest_repository_memory(repo_slug: str) -> int:
    """
    Main pipeline to fetch organizational memory from GitHub and 
    ingest it into the Cognee knowledge graph.
    """
    token = os.environ.get("GITHUB_TOKEN")
    if not token or token == "your_github_token_here":
        raise ValueError("GITHUB_TOKEN environment variable is not set or invalid")
    
    auth = Auth.Token(token)
    g = Github(auth=auth)
    
    repo = g.get_repo(repo_slug)
    last_ingested = get_last_ingested_time(repo_slug)
    new_ingest_time = datetime.now(timezone.utc)
    
    text_chunks = []
    
    # 1. Fetch closed issues
    logger.info(f"Fetching closed issues for {repo_slug} since {last_ingested}...")
    issues = repo.get_issues(state="closed", since=last_ingested)
    for issue in issues:
        # GitHub API returns PRs as issues, so filter them out
        if not issue.pull_request:
            text_chunks.append(format_issue(issue))
            
    # 2. Fetch merged PRs
    logger.info(f"Fetching merged PRs for {repo_slug}...")
    prs = repo.get_pulls(state="closed", sort="updated", direction="desc")
    for pr in prs:
        # PyGithub doesn't support 'since' for PRs directly, so we break when older
        if pr.updated_at.replace(tzinfo=timezone.utc) <= last_ingested:
            break
        if pr.merged:
            text_chunks.append(format_pr(pr))
            
    # 3. Fetch key docs
    logger.info(f"Fetching architectural docs for {repo_slug}...")
    docs = fetch_markdown_docs(repo)
    text_chunks.extend(docs)
    
    if not text_chunks:
        logger.info(f"No new memory items to ingest for {repo_slug}.")
        set_last_ingested_time(repo_slug, new_ingest_time)
        return 0
        
    logger.info(f"Found {len(text_chunks)} new memory chunks. Ingesting to Cognee dataset '{repo_slug}'...")
    
    # 4. Cognee ingestion
    await cognee.add(text_chunks)
    
    # Register rules for freshness
    for chunk in text_chunks:
        # Extract source (e.g. Issue #18 or PR #44)
        if "[Issue #" in chunk or "[PR #" in chunk:
            source = chunk.split("]")[0].replace("[", "").split(" -")[0]
            register_rule(repo_slug, source)
    
    logger.info("Cognifying memory (building knowledge graph)...")
    await cognee.cognify()
    
    # Mark completion
    set_last_ingested_time(repo_slug, new_ingest_time)
    logger.info(f"Ingestion completely successfully for {repo_slug}.")
    
    return len(text_chunks)

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    
    import sys
    if len(sys.argv) > 1:
        repo_slug = sys.argv[1]
        asyncio.run(ingest_repository_memory(repo_slug))
    else:
        print("Usage: python -m backend.memory.ingest <owner/repo>")
