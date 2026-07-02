import os
import logging
from typing import List

import cognee
from groq import AsyncGroq

logger = logging.getLogger(__name__)

# Number of top memory results to return from the knowledge graph
TOP_N_RESULTS = 5


async def summarize_pr_diff(diff: str) -> str:
    """
    Summarizes a raw PR diff into 2-3 focused sentences using Groq.
    Raw diffs are noisy; this creates a cleaner retrieval query.
    """
    groq_api_key = os.environ.get("GROQ_API_KEY")
    if not groq_api_key or groq_api_key == "your_groq_api_key_here":
        raise ValueError("GROQ_API_KEY environment variable is not set or invalid")

    client = AsyncGroq(api_key=groq_api_key)

    # Truncate extremely large diffs to avoid token limits
    truncated_diff = diff[:8000] if len(diff) > 8000 else diff

    prompt = (
        "You are a senior software engineer. "
        "Summarize the following GitHub Pull Request diff in 2-3 concise sentences. "
        "Focus on WHAT is being changed and WHY it might matter from an architectural or business-logic standpoint. "
        "Do not mention syntax, formatting, or variable names. "
        "Output ONLY the summary, no preamble.\n\n"
        f"PR DIFF:\n{truncated_diff}"
    )

    chat_completion = await client.chat.completions.create(
        messages=[{"role": "user", "content": prompt}],
        model="llama-3.3-70b-versatile",
        temperature=0.1,
        max_tokens=200,
    )

    summary = chat_completion.choices[0].message.content.strip()
    logger.info(f"PR diff summarized: {summary[:100]}...")
    return summary


async def retrieve_relevant_memory(pr_diff: str, repo_slug: str) -> List[str]:
    """
    Main retrieval pipeline:
    1. Summarizes the PR diff into a focused query using Groq.
    2. Queries the Cognee knowledge graph for relevant memory chunks.
    3. Returns the top-N memory chunks as a list of strings.

    Args:
        pr_diff: The raw unified diff string of the PR.
        repo_slug: The GitHub repo slug (e.g., "owner/repo") used as dataset_name.

    Returns:
        A list of relevant memory chunk strings from the knowledge graph.
    """
    logger.info(f"Starting retrieval for repo: {repo_slug}")

    # Step 1: Summarize the noisy diff into a clean semantic query
    logger.info("Summarizing PR diff with Groq...")
    pr_summary = await summarize_pr_diff(pr_diff)
    logger.info(f"Retrieval query: {pr_summary}")

    # Step 2: Query the Cognee knowledge graph with the summarized query
    logger.info(f"Querying Cognee memory graph (dataset: '{repo_slug}')...")
    try:
        results = await cognee.recall(query=pr_summary, dataset_name=repo_slug)
    except Exception as e:
        logger.error(f"Cognee recall failed: {e}")
        raise RuntimeError(
            f"Failed to query Cognee knowledge graph for '{repo_slug}'. "
            "Ensure the repository has been ingested first via ingest_repository_memory()."
        ) from e

    # Step 3: Extract and return top-N text results
    memory_chunks = []
    for result in results[:TOP_N_RESULTS]:
        # Cognee recall results can be DataPoint objects or plain strings
        if hasattr(result, "text"):
            memory_chunks.append(result.text)
        elif hasattr(result, "content"):
            memory_chunks.append(result.content)
        elif isinstance(result, str):
            memory_chunks.append(result)
        else:
            # Fallback: convert to string representation
            memory_chunks.append(str(result))

    logger.info(
        f"Retrieved {len(memory_chunks)} memory chunks from Cognee for query: '{pr_summary[:60]}...'"
    )
    return memory_chunks


if __name__ == "__main__":
    import asyncio
    from dotenv import load_dotenv

    load_dotenv()

    # Quick smoke test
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
        repo = "your-org/mock-repo"
        chunks = await retrieve_relevant_memory(sample_diff, repo)
        print(f"\n--- Retrieved {len(chunks)} memory chunks ---")
        for i, chunk in enumerate(chunks, 1):
            print(f"\n[{i}] {chunk[:300]}")

    asyncio.run(smoke_test())
