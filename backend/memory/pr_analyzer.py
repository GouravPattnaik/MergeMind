"""
pr_analyzer.py — Smart PR analysis for MergeMind.

Responsibilities:
  1. Detect whether a PR diff contains .md documentation changes.
  2. If docs AND code changed together, treat it as an intentional rule update —
     do NOT flag violations (the developer updated the rule AND the code together).
  3. Extract the new/changed doc content so Cognee can be re-ingested immediately.
  4. Detect other interesting signals: deleted rules, comment-only code changes, etc.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import List

logger = logging.getLogger(__name__)

# Patterns for recognising doc file paths inside a unified diff header
_DOC_PATH_PATTERN = re.compile(r"^diff --git a/(.*\.md) b/", re.MULTILINE)
_CODE_PATH_PATTERN = re.compile(
    r"^diff --git a/(.*\.(py|js|ts|java|go|rb|rs|cs|cpp|c|h|kt|swift)) b/",
    re.MULTILINE,
)

# Matches added lines inside a diff hunk (lines beginning with +, not +++)
_ADDED_LINE_PATTERN = re.compile(r"^\+(?!\+\+)(.+)", re.MULTILINE)
_REMOVED_LINE_PATTERN = re.compile(r"^-(?!--)(.+)", re.MULTILINE)


@dataclass
class PRAnalysis:
    """Result of analyzing a PR diff for documentation-awareness."""

    has_doc_changes: bool = False
    has_code_changes: bool = False
    changed_doc_files: List[str] = field(default_factory=list)
    changed_code_files: List[str] = field(default_factory=list)
    added_doc_content: str = ""   # New text added to .md files — feed into Cognee
    removed_doc_content: str = "" # Text removed from .md files — may indicate rule deletion

    @property
    def is_intentional_rule_update(self) -> bool:
        """
        True when a PR changes BOTH code AND documentation in the same commit.
        This signals the developer deliberately updated a rule AND the code to match.
        MergeMind should NOT flag violations in this case — instead it should
        re-ingest the updated docs and post a confirmatory comment.
        """
        return self.has_doc_changes and self.has_code_changes

    @property
    def is_doc_only_update(self) -> bool:
        """True when the PR only touches documentation — trigger a memory refresh."""
        return self.has_doc_changes and not self.has_code_changes

    @property
    def is_rule_deletion(self) -> bool:
        """
        True when lines were REMOVED from a doc file but nothing was added.
        Could indicate a rule was intentionally retired.
        """
        return (
            self.has_doc_changes
            and bool(self.removed_doc_content.strip())
            and not bool(self.added_doc_content.strip())
        )


def analyze_pr_diff(pr_diff: str) -> PRAnalysis:
    """
    Parses a unified diff string and returns a PRAnalysis describing
    whether the PR is a doc update, code update, or both.

    Args:
        pr_diff: Raw unified diff string from the GitHub API.

    Returns:
        PRAnalysis dataclass with detailed breakdown.
    """
    analysis = PRAnalysis()

    # ── Detect changed file types ────────────────────────────────────────────
    doc_files = _DOC_PATH_PATTERN.findall(pr_diff)
    code_files = _CODE_PATH_PATTERN.findall(pr_diff)

    # code_files is a list of tuples (path, extension) — extract just paths
    code_paths = [match[0] for match in code_files]

    analysis.changed_doc_files = doc_files
    analysis.changed_code_files = code_paths
    analysis.has_doc_changes = bool(doc_files)
    analysis.has_code_changes = bool(code_paths)

    if analysis.has_doc_changes:
        logger.info(
            f"PR modifies {len(doc_files)} doc file(s): {doc_files}"
        )

    # ── Extract added/removed text from doc sections of the diff ─────────────
    if analysis.has_doc_changes:
        # Split the diff into per-file sections
        sections = re.split(r"(?=^diff --git)", pr_diff, flags=re.MULTILINE)
        for section in sections:
            if not _DOC_PATH_PATTERN.match(section):
                continue
            added_lines = _ADDED_LINE_PATTERN.findall(section)
            removed_lines = _REMOVED_LINE_PATTERN.findall(section)
            analysis.added_doc_content += "\n".join(added_lines) + "\n"
            analysis.removed_doc_content += "\n".join(removed_lines) + "\n"

    return analysis


def build_update_comment(analysis: PRAnalysis) -> str:
    """
    Builds a friendly PR comment to post when a documentation update is detected.
    Replaces the violation warning with a confirmation that MergeMind has learned
    the new rule.
    """
    if analysis.is_intentional_rule_update:
        doc_list = "\n".join(f"  - `{f}`" for f in analysis.changed_doc_files)
        return (
            "## ✅ MergeMind: Organizational Memory Updated\n\n"
            "This PR updates both documentation and code together. "
            "MergeMind has treated this as an **intentional rule change** "
            "and has suppressed violation detection for this PR.\n\n"
            f"**Updated documentation files:**\n{doc_list}\n\n"
            "The new rules have been queued for ingestion into the organizational "
            "memory graph. Future PRs will be checked against the updated rules.\n\n"
            "---\n"
            "*MergeMind only flags changes that contradict documented history. "
            "Updating the docs and code together is the correct way to evolve a rule.*"
        )

    if analysis.is_doc_only_update:
        doc_list = "\n".join(f"  - `{f}`" for f in analysis.changed_doc_files)
        return (
            "## 📚 MergeMind: Documentation Change Detected\n\n"
            "This PR only modifies documentation. MergeMind has scheduled a "
            "memory refresh — future PRs will be checked against the updated rules.\n\n"
            f"**Changed files:**\n{doc_list}\n\n"
            "---\n"
            "*No code violation checks were run for this doc-only PR.*"
        )

    if analysis.is_rule_deletion:
        doc_list = "\n".join(f"  - `{f}`" for f in analysis.changed_doc_files)
        return (
            "## 🗑️ MergeMind: Rule Deletion Detected\n\n"
            "Lines were removed from a documentation file but nothing was added. "
            "This may indicate a business rule has been **retired**. "
            "MergeMind will refresh memory and will no longer enforce the removed rule.\n\n"
            f"**Affected files:**\n{doc_list}\n\n"
            "---\n"
            "*If this was accidental, restore the documentation lines and re-push.*"
        )

    return ""
