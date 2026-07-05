import os
import json
import logging
from dataclasses import dataclass
from typing import List, Optional

from groq import AsyncGroq
from backend.memory.freshness import touch_rule, get_freshness_score

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class ViolationResult:
    """Returned when the LLM detects a memory violation."""
    violated: bool          # Always True for this type
    rule: str               # The specific rule that was broken
    source: str             # Citation — e.g. "Issue #18" or "PR #44"
    explanation: str        # Precise explanation of how the diff breaks the rule
    confidence: str = "high"  # "high" | "medium" | "low" — LLM self-assessed


@dataclass
class CleanResult:
    """Returned when NO violation is detected. MergeMind stays silent."""
    violated: bool = False  # Always False


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

GUARDIAN_SYSTEM_PROMPT = """\
You are the Organizational Memory Guardian for an engineering team.
Your ONLY job is to detect whether a code change violates a previously established \
organizational rule, business decision, or past incident resolution that is recorded \
in the team's memory.

RULES FOR YOUR ANALYSIS:
1. Compare the PR diff STRICTLY against the provided memory chunks.
2. Only flag a violation if the diff DIRECTLY contradicts or circumvents a specific rule \
   captured in the memory.
3. Do NOT flag style issues, naming conventions, or general best-practice suggestions \
   unless they are explicitly documented in the memory chunks.
4. Do NOT invent rules. If the memory chunks do not contain a relevant rule, respond with \
   violated=false.
5. Silence is the feature — false positives destroy trust. When in doubt, respond with \
   violated=false.
6. Your confidence must reflect how clearly the diff violates the memory. \
   Use "high" only when the match is unambiguous.

OUTPUT FORMAT — respond with ONLY a valid JSON object, no explanation, no markdown fences:

If a violation is found:
{"violated": true, "rule": "<short rule statement>", "source": "<Issue #N or PR #N>", "explanation": "<precise explanation citing the diff line and memory source>", "confidence": "<high|medium|low>"}

If no violation is found:
{"violated": false}
"""


def _build_user_message(pr_diff: str, memory_chunks: List[str]) -> str:
    """Formats the user-turn message combining the diff and retrieved memory."""
    chunks_text = "\n\n---\n\n".join(
        f"[Memory {i + 1}]\n{chunk}" for i, chunk in enumerate(memory_chunks)
    )
    # Truncate the diff to keep the full prompt within context limits
    truncated_diff = pr_diff[:6000] if len(pr_diff) > 6000 else pr_diff

    return (
        f"RETRIEVED ORGANIZATIONAL MEMORY:\n{chunks_text}\n\n"
        f"{'=' * 60}\n\n"
        f"PR DIFF TO REVIEW:\n{truncated_diff}"
    )


# ---------------------------------------------------------------------------
# Core detection function
# ---------------------------------------------------------------------------

async def detect_memory_violation(
    pr_diff: str,
    memory_chunks: List[str],
    repo_slug: str
) -> Optional[ViolationResult]:
    """
    Runs the violation-detection LLM call.

    Args:
        pr_diff:        Raw unified diff string of the PR.
        memory_chunks:  Top-N relevant memory strings from retrieve_relevant_memory().

    Returns:
        ViolationResult  — if a violation is detected.
        None             — if the PR is clean (MergeMind stays silent).
    """
    if not memory_chunks:
        logger.info("No memory chunks provided; skipping detection (no context to compare against).")
        return None

    groq_api_key = os.environ.get("GROQ_API_KEY")
    if not groq_api_key or groq_api_key == "your_groq_api_key_here":
        raise ValueError("GROQ_API_KEY environment variable is not set or invalid")

    client = AsyncGroq(api_key=groq_api_key)

    user_message = _build_user_message(pr_diff, memory_chunks)

    logger.info("Calling Groq (Llama 3.3 70B) for violation detection...")
    chat_completion = await client.chat.completions.create(
        messages=[
            {"role": "system", "content": GUARDIAN_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        model="llama-3.3-70b-versatile",
        temperature=0.0,       # Deterministic — we want consistent, auditable decisions
        max_tokens=400,
        response_format={"type": "json_object"},  # Enforce JSON output
    )

    raw_response = chat_completion.choices[0].message.content.strip()
    logger.info(f"Raw LLM response: {raw_response}")

    # Parse the JSON response
    try:
        data = json.loads(raw_response)
    except json.JSONDecodeError as e:
        logger.error(f"LLM returned invalid JSON: {raw_response!r}")
        raise ValueError(f"LLM returned non-JSON response: {e}") from e

    if not data.get("violated", False):
        logger.info("No memory violation detected. MergeMind stays silent. ✅")
        return None

    # Validate required fields are present before constructing result
    required = ("rule", "source", "explanation")
    missing = [f for f in required if not data.get(f)]
    if missing:
        logger.warning(
            f"LLM signalled a violation but missing fields {missing}. "
            f"Treating as no violation to avoid false positives."
        )
        return None

    result = ViolationResult(
        violated=True,
        rule=data["rule"],
        source=data["source"],
        explanation=data["explanation"],
        confidence=data.get("confidence", "high"),
    )
    
    # Touch rule for freshness tracking
    touch_rule(repo_slug, result.source)
    
    logger.warning(
        f"⚠️  VIOLATION DETECTED | Rule: {result.rule} | Source: {result.source} | "
        f"Confidence: {result.confidence}"
    )
    return result


def format_violation_report(violation: ViolationResult, repo_slug: str) -> str:
    """
    Formats a ViolationResult into a human-readable report string
    suitable for posting as a GitHub review comment or MCP response.
    """
    confidence_badge = "🔴 HIGH CONFIDENCE VIOLATION — MergeMind is blocking this PR." if violation.confidence.lower() == "high" else "🟡 MEDIUM CONFIDENCE — MergeMind flagged a possible violation."
    
    freshness_score = get_freshness_score(repo_slug, violation.source)
    freshness_warning = ""
    if freshness_score < 50:
        freshness_warning = f"\n\n> ⚠️ **Note:** This rule has a freshness score of {freshness_score}/100. Consider reviewing whether it is still current before enforcing it.\n"

    return (
        f"## ⚠️ MergeMind: Organizational Memory Violation Detected\n\n"
        f"{confidence_badge}\n\n"
        f"**Rule Violated:** {violation.rule}\n\n"
        f"**Source:** {violation.source}\n\n"
        f"**Explanation:** {violation.explanation}\n\n"
        f"---\n"
        f"*MergeMind only flags changes that contradict your team's established history. "
        f"This violation was identified by cross-referencing the PR diff against past "
        f"incidents and decisions recorded in organizational memory.*"
        f"{freshness_warning}\n\n"
        f"**To dispute this finding, run `explain_rule('{repo_slug}', '{violation.source}')` in your MCP client.**\n\n"
        f"---\n"
        f"💡 **False Positive / Override**\n"
        f"If this is a false positive or an intentional rule change, please reply to this thread with `False Positive` or `/override`. "
        f"MergeMind will acknowledge your override and allow the PR to pass. "
        f"*(Note: If the architectural rules have actually changed, please remember to update the corresponding `.md` documentation files so I can learn from them!)*"
    )


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import asyncio
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(level=logging.INFO)

    sample_diff = """\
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

    sample_memory = [
        "[Issue #18 - Resolved] Payment Service: Discount must not exceed 50% due to financial "
        "incident in Q2 2024 where a 70% discount caused a $200k revenue loss. "
        "Hardcoded cap introduced in PR #44.",
        "[PR #44 - Merged] Auth: Introduced strict discount cap validation. "
        "All discount logic must check pct <= 0.50 before applying.",
    ]

    async def run():
        result = await detect_memory_violation(sample_diff, sample_memory, "mock/repo")
        if result:
            print("\n" + format_violation_report(result, "mock/repo"))
        else:
            print("\n✅ No violations found — PR is clean.")

    asyncio.run(run())
