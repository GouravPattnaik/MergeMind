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
        violation = await detect_memory_violation(pr_diff, memory_chunks)
        
        if violation:
            report = format_violation_report(violation)
            return [types.TextContent(type="text", text=report)]
        else:
            return [types.TextContent(type="text", text="No violations detected. PR is clean. ✅")]

            
    elif name == "list_memory_summary":
        repo_name = arguments["repo_name"]
        try:
            results = await cognee.recall(query="What are the key rules, decisions, and incidents in this repository?", dataset_name=repo_name)
            summary_parts = [f"MergeMind knows the following key context for {repo_name}:\n"]
            for i, result in enumerate(results[:5], 1):
                text = result.text if hasattr(result, 'text') else str(result)
                summary_parts.append(f"({i}) {text[:150]}...")
            return [types.TextContent(type="text", text="\n".join(summary_parts))]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Could not retrieve memory summary. Error: {e}")]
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
