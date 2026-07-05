import os
import asyncio
import logging
import urllib.request
from typing import Any

from mcp.server import Server
import mcp.types as types
from mcp.server.stdio import stdio_server

from github import Github, Auth

from backend.memory.ingest import ingest_repository_memory
from backend.memory.retrieve import retrieve_relevant_memory
from backend.memory.detect import detect_memory_violation, format_violation_report
from backend.memory.pr_analyzer import analyze_pr_diff, build_update_comment
from backend.memory.cross_repo import retrieve_cross_repo_memory, link_repositories
import cognee


logger = logging.getLogger(__name__)

app = Server("mergemind")

@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="ingest_repository_memory",
            description="Ingests issues, PRs, and docs from a GitHub repository to build an organizational memory graph.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "GitHub repository slug in the format 'owner/repo'"}
                },
                "required": ["repo_name"]
            }
        ),
        types.Tool(
            name="check_pr_for_memory_violations",
            description="Checks a GitHub PR against the organizational memory graph to detect rule violations.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "GitHub repository slug"},
                    "pr_number": {"type": "integer", "description": "Pull request number"}
                },
                "required": ["repo_name", "pr_number"]
            }
        ),
        types.Tool(
            name="list_memory_summary",
            description="Lists a summary of the organizational memory learned for a repository.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "GitHub repository slug"}
                },
                "required": ["repo_name"]
            }
        ),
        types.Tool(
            name="explain_rule",
            description="Given a source reference, retrieve and explain the full organizational context behind the rule it established.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "GitHub repository slug (e.g. 'owner/repo')"},
                    "source": {"type": "string", "description": "The source citation string (e.g. 'Issue #18')"}
                },
                "required": ["repo_name", "source"]
            }
        ),
        types.Tool(
            name="get_stale_rules",
            description="Returns a list of rules that may be outdated for a repository, with their freshness scores.",
            inputSchema={
                "type": "object",
                "properties": {
                    "repo_name": {"type": "string", "description": "GitHub repository slug"}
                },
                "required": ["repo_name"]
            }
        ),
        types.Tool(
            name="link_repositories",
            description="Links a primary repository to dependent repositories for cross-repo memory checking.",
            inputSchema={
                "type": "object",
                "properties": {
                    "primary_repo": {"type": "string", "description": "The upstream repository (e.g. 'owner/backend')"},
                    "dependent_repos": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of repositories that depend on the primary (e.g. ['owner/frontend'])"
                    }
                },
                "required": ["primary_repo", "dependent_repos"]
            }
        )
    ]

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    if name == "ingest_repository_memory":
        repo_name = arguments["repo_name"]
        num_items = await ingest_repository_memory(repo_name)
        return [types.TextContent(type="text", text=f"Memory ingested for {repo_name}. {num_items} items processed.")]
        
    elif name == "check_pr_for_memory_violations":
        repo_name = arguments["repo_name"]
        pr_number = arguments["pr_number"]
        
        token = os.environ.get("GITHUB_TOKEN")
        if not token or token == "your_github_token_here":
            return [types.TextContent(type="text", text="Error: GITHUB_TOKEN environment variable is not set.")]
            
        g = Github(auth=Auth.Token(token))
        repo = g.get_repo(repo_name)
        pr = repo.get_pull(pr_number)
        
        req = urllib.request.Request(pr.url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.v3.diff"})
        with urllib.request.urlopen(req) as response:
            pr_diff = response.read().decode('utf-8')
        
        # Smart doc-awareness: check if this PR is an intentional rule update
        analysis = analyze_pr_diff(pr_diff)
        
        if analysis.is_intentional_rule_update:
            await ingest_repository_memory(repo_name)
            doc_list = ", ".join(f"`{f}`" for f in analysis.changed_doc_files)
            return [types.TextContent(type="text", text=(
                f"✅ **Intentional Rule Update Detected** — this PR updates both code and documentation ({doc_list}). "
                "MergeMind has skipped violation detection and re-ingested the updated docs into memory. "
                "Future PRs will be checked against the new rules."
            ))]
        
        if analysis.is_doc_only_update:
            await ingest_repository_memory(repo_name)
            return [types.TextContent(type="text", text=(
                "📚 **Doc-only PR** — no code changes detected. MergeMind has refreshed the memory graph "
                "with the updated documentation. No violation check was run."
            ))]
        
        if analysis.is_rule_deletion:
            await ingest_repository_memory(repo_name)
            return [types.TextContent(type="text", text=(
                "🗑️ **Rule Deletion Detected** — lines were removed from documentation without replacement. "
                "MergeMind has refreshed memory. The retired rule will no longer be enforced."
            ))]
        
        memory_chunks = await retrieve_relevant_memory(pr_diff, repo_name)
        
        cross_repo_chunks = await retrieve_cross_repo_memory(pr_diff, repo_name)
        if cross_repo_chunks:
            memory_chunks.extend(cross_repo_chunks)
            
        violation = await detect_memory_violation(pr_diff, memory_chunks, repo_name)
        
        if violation:
            report = format_violation_report(violation, repo_name)
            action_taken = "BLOCKED" if violation.confidence.lower() == "high" else "WARNED" if violation.confidence.lower() == "medium" else "LOGGED_SILENT"
            return [types.TextContent(type="text", text=f"[{action_taken}]\n{report}")]
        else:
            return [types.TextContent(type="text", text="No violations detected. PR is clean. ✅")]

            
    elif name == "list_memory_summary":
        repo_name = arguments["repo_name"]
        try:
            results = await cognee.recall("What are the key rules, decisions, and incidents in this repository?")
            summary_parts = [f"MergeMind knows the following key context for {repo_name}:\n"]
            for i, result in enumerate(results[:5], 1):
                text = result.text if hasattr(result, 'text') else str(result)
                summary_parts.append(f"({i}) {text[:150]}...")
            return [types.TextContent(type="text", text="\n".join(summary_parts) + "\n\nUse `explain_rule('owner/repo', 'Issue #18')` to get the full backstory on any rule.")]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Could not retrieve memory summary. Error: {e}")]
            
    elif name == "explain_rule":
        repo_name = arguments["repo_name"]
        source = arguments["source"]
        
        token = os.environ.get("GITHUB_TOKEN")
        if not token or token == "your_github_token_here":
            return [types.TextContent(type="text", text="Error: GITHUB_TOKEN environment variable is not set.")]
            
        g = Github(auth=Auth.Token(token))
        repo = g.get_repo(repo_name)
        
        content = ""
        try:
            if source.lower().startswith("issue #"):
                num = int(source.split("#")[1].strip())
                issue = repo.get_issue(num)
                content = f"Title: {issue.title}\nBody: {issue.body}\n"
                for c in issue.get_comments():
                    content += f"Comment: {c.body}\n"
            elif source.lower().startswith("pr #"):
                num = int(source.split("#")[1].strip())
                pr = repo.get_pull(num)
                content = f"Title: {pr.title}\nBody: {pr.body}\n"
                for c in pr.get_issue_comments():
                    content += f"Comment: {c.body}\n"
                for r in pr.get_reviews():
                    if r.body:
                        content += f"Review: {r.body}\n"
        except Exception as e:
            return [types.TextContent(type="text", text=f"Failed to fetch {source} from GitHub: {e}")]

        try:
            memory_chunks = await cognee.recall(source)
            chunks_text = "\n".join(str(c.text if hasattr(c, 'text') else c) for c in memory_chunks)
        except Exception as e:
            chunks_text = f"Failed to retrieve memory chunks: {e}"

        from groq import AsyncGroq
        groq_api_key = os.environ.get("GROQ_API_KEY")
        if not groq_api_key or groq_api_key == "your_groq_api_key_here":
            return [types.TextContent(type="text", text="Error: GROQ_API_KEY environment variable is not set.")]
        
        client = AsyncGroq(api_key=groq_api_key)
        
        prompt = f"""You are MergeMind's historian. Given the original GitHub issue/PR content and related memory,
write a concise but complete explanation of:
1. What happened (the incident or decision)
2. What rule was established as a result
3. Why the rule matters (business/technical impact)
4. What developers should do instead

Be factual. Do not invent anything not in the provided context.

GitHub Content:
{content}

Related Memory:
{chunks_text}"""
        
        try:
            chat_completion = await client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model="llama-3.3-70b-versatile",
                temperature=0.0
            )
            explanation = chat_completion.choices[0].message.content.strip()
            return [types.TextContent(type="text", text=f"## 📖 Rule Origin: {source}\n\n{explanation}")]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error generating explanation: {e}")]
            
    elif name == "get_stale_rules":
        repo_name = arguments["repo_name"]
        from backend.memory.freshness import get_stale_rules
        stale = get_stale_rules(repo_name)
        
        if not stale:
            return [types.TextContent(type="text", text=f"No stale rules found for {repo_name}.")]
            
        report = [f"## Stale Rules for {repo_name}\n"]
        for r in stale:
            report.append(f"- **{r['source']}**: {r['status']} (Score: {r['freshness_score']}/100, Last triggered: {r['last_triggered_at'] or 'Never'})")
            
        return [types.TextContent(type="text", text="\n".join(report))]
        
    elif name == "link_repositories":
        primary = arguments["primary_repo"]
        dependents = arguments["dependent_repos"]
        
        success = link_repositories(primary, dependents)
        if success:
            return [types.TextContent(type="text", text=f"Successfully linked {primary} to dependents: {', '.join(dependents)}.")]
        else:
            return [types.TextContent(type="text", text=f"Failed to link repositories.")]
            
    else:
        raise ValueError(f"Unknown tool: {name}")

async def main():
    # Load dotenv if running directly
    from dotenv import load_dotenv
    load_dotenv()
    
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())

if __name__ == "__main__":
    asyncio.run(main())
