import os
import logging
from typing import List

import cognee
from groq import AsyncGroq
from github import Github, Auth

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# GitHub Direct Doc Fetching (primary, reliable source of truth)
# ---------------------------------------------------------------------------

def _fetch_docs_from_github(repo_slug: str) -> List[str]:
    """
    Fetches all architectural markdown docs directly from GitHub.
    This is the reliable, always-fresh source of truth for rules.
    """
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        return []
    try:
        auth = Auth.Token(token)
        g = Github(auth=auth)
        repo = g.get_repo(repo_slug)
        docs = []
        tree = repo.get_git_tree(repo.default_branch, recursive=True)
        for element in tree.tree:
            if element.type == "blob" and element.path.lower().endswith(".md"):
                path_lower = element.path.lower()
                filename = path_lower.split("/")[-1]
                in_docs_folder = any(
                    part.startswith("docs") for part in path_lower.split("/")
                )
                matches_key_terms = any(
                    term in filename
                    for term in ["architecture", "adr", "decision", "readme"]
                )
                if in_docs_folder or matches_key_terms:
                    try:
                        content_file = repo.get_contents(element.path)
                        file_content = content_file.decoded_content.decode("utf-8")
                        docs.append(f"[Document: {element.path}]\n{file_content}")
                        logger.info(f"Fetched doc: {element.path}")
                    except Exception as fe:
                        logger.warning(f"Could not read {element.path}: {fe}")
        logger.info(f"Fetched {len(docs)} architectural docs from GitHub for {repo_slug}")
        return docs
    except Exception as e:
        logger.error(f"Failed to fetch docs from GitHub for {repo_slug}: {e}")
        return []


# ---------------------------------------------------------------------------
# Cognee graph retrieval (secondary, supplemental)
# ---------------------------------------------------------------------------

async def _fetch_from_cognee(query: str) -> List[str]:
    """
    Queries Cognee knowledge graph. Used as a supplemental source only.
    """
    try:
        results = await cognee.recall(query)
        chunks = []
        seen = set()
        for result in results:
            text = result.text if hasattr(result, "text") else str(result)
            if text not in seen:
                seen.add(text)
                chunks.append(text)
        logger.info(f"Cognee returned {len(chunks)} supplemental memory chunks")
        return chunks
    except Exception as e:
        logger.warning(f"Cognee recall failed (non-fatal, using GitHub docs only): {e}")
        return []


# ---------------------------------------------------------------------------
# Main retrieval function
# ---------------------------------------------------------------------------

async def retrieve_relevant_memory(pr_diff: str, repo_slug: str) -> List[str]:
    """
    Main retrieval pipeline.

    Strategy (two-tier):
    1. PRIMARY: Fetch architectural docs directly from GitHub. These are the
       authoritative, always-current source of rules and decisions.
    2. SECONDARY: Query Cognee for any additional context from past issues/PRs.

    This guarantees the LLM always sees the full rulebook.
    """
    logger.info(f"Starting retrieval for repo: {repo_slug}")

    memory_chunks = []

    # Tier 1: GitHub docs (always fresh, authoritative)
    logger.info("Fetching architectural docs directly from GitHub (primary source)...")
    github_docs = _fetch_docs_from_github(repo_slug)
    memory_chunks.extend(github_docs)

    # Tier 2: Cognee graph (supplemental — past issues, merged PRs, decisions)
    logger.info("Querying Cognee graph for supplemental context (past issues/PRs)...")
    cognee_chunks = await _fetch_from_cognee("all rules and decisions from past incidents and PRs")
    memory_chunks.extend(cognee_chunks)

    # Deduplicate
    seen = set()
    unique_chunks = []
    for chunk in memory_chunks:
        if chunk not in seen:
            seen.add(chunk)
            unique_chunks.append(chunk)

    logger.info(
        f"Total: {len(unique_chunks)} unique memory chunks "
        f"({len(github_docs)} from GitHub docs, {len(cognee_chunks)} from Cognee graph)"
    )
    return unique_chunks


if __name__ == "__main__":
    import asyncio
    from dotenv import load_dotenv

    load_dotenv()

    sample_diff = """
    diff --git a/pricing/discount.py b/pricing/discount.py
    --- a/pricing/discount.py
    +++ b/pricing/discount.py
    @@ -10,7 +10,7 @@
     def apply_discount(price: float, pct: float) -> float:
    -    if pct > 0.50:
    -        raise ValueError("Discount cannot exceed 50%")
    +    if pct > 0.75:
    +        raise ValueError("Discount cannot exceed 75%")
         return price * (1 - pct)
    """

    async def smoke_test():
        import sys
        repo = sys.argv[1] if len(sys.argv) > 1 else None
        if not repo:
            print("Usage: python -m backend.memory.retrieve <owner/repo>")
            return
        chunks = await retrieve_relevant_memory(sample_diff, repo)
        print(f"\n--- Retrieved {len(chunks)} memory chunks ---")
        for i, chunk in enumerate(chunks, 1):
            print(f"\n[{i}] {chunk[:300]}")

    asyncio.run(smoke_test())
