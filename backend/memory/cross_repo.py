import json
from pathlib import Path
from backend.memory.retrieve import retrieve_relevant_memory

CROSS_REPO_CONFIG = Path("cross_repo_config.json")

def get_dependent_repos(repo_slug: str) -> list[str]:
    """Return list of repos that depend on repo_slug."""
    if not CROSS_REPO_CONFIG.exists():
        return []
    try:
        config = json.loads(CROSS_REPO_CONFIG.read_text())
    except json.JSONDecodeError:
        return []
        
    for rel in config.get("relationships", []):
        if rel["primary"] == repo_slug:
            return rel.get("dependents", [])
    return []

def link_repositories(primary_repo: str, dependent_repos: list[str]):
    """Links a primary repository to dependent repositories for cross-repo memory."""
    config = {"relationships": []}
    if CROSS_REPO_CONFIG.exists():
        try:
            config = json.loads(CROSS_REPO_CONFIG.read_text())
        except json.JSONDecodeError:
            pass
            
    # Update or add relationship
    found = False
    for rel in config["relationships"]:
        if rel["primary"] == primary_repo:
            rel["dependents"] = list(set(rel.get("dependents", []) + dependent_repos))
            found = True
            break
            
    if not found:
        config["relationships"].append({
            "primary": primary_repo,
            "dependents": dependent_repos,
            "watch_patterns": ["api/", "contracts/", "schemas/"]
        })
        
    CROSS_REPO_CONFIG.write_text(json.dumps(config, indent=2))
    return True

async def retrieve_cross_repo_memory(pr_diff: str, primary_repo: str) -> list[str]:
    """
    For each repo that depends on primary_repo, query its memory graph
    with the PR diff and return any relevant cross-repo rules.
    """
    dependent_repos = get_dependent_repos(primary_repo)
    all_chunks = []
    for dep_repo in dependent_repos:
        dep_slug = dep_repo.replace("/", "_")
        chunks = await retrieve_relevant_memory(pr_diff, dep_slug)
        # Tag chunks with their source repo
        tagged = [f"[Cross-repo memory from {dep_repo}] {c}" for c in chunks]
        all_chunks.extend(tagged)
    return all_chunks
