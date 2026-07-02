# MergeMind 🧠

> **Tagline:** *Your codebase changes. Your organizational memory shouldn't.*

MergeMind is an **AI Organizational Memory Guardian** exposed as an **MCP Server**. While other AI tools (GitHub Copilot, Claude, GitAgent) review your code for syntax, bugs, and logic — MergeMind does something fundamentally different.

It remembers **why** your code was written a certain way.

MergeMind ingests your organization's history — closed issues, merged PRs, incident reports, architecture decisions, and business rules — into a persistent **Cognee knowledge graph**. When a new PR is opened, it checks whether any code change **contradicts or violates** an established organizational rule. If it does, it flags it directly as a reviewer comment.

> ❌ Not "this code has a bug."  
> ✅ "This change violates Business Rule BR-12, which was established after Incident #18 six months ago."

---

## The Problem We Solve

Existing AI PR reviewers analyze code **in isolation**. They don't know:
- That the discount field must never exceed 50% because of a past financial incident.
- That API endpoint `/v1/users` was deprecated and must not be re-used.
- That the authentication flow must always use JWT, per a decision made in Q3 architecture review.

This organizational context lives in old issues, Slack threads, and people's heads — and it gets violated silently in PRs every day.

---

## How MergeMind Works

1. **Ingest:** Connect MergeMind to any GitHub repository. It uses `PyGithub` to parse closed issues, merged PRs, and docs — building a persistent knowledge graph using **Cognee AI Memory**.
2. **Check:** When a new PR is opened, the PR diff is retrieved and run against the Cognee knowledge graph.
3. **Detect:** An LLM (Groq/OpenAI) acts as an "Organizational Memory Guardian" — it ONLY speaks up when the PR **violates** an established rule.
4. **Flag:** The violation is returned as a reviewer comment, citing the exact historical source (e.g., "See Issue #18").

---

## Use MergeMind in Your IDE (MCP Server)

MergeMind is built as an **MCP (Model Context Protocol) Server**. This means you can use it directly inside **Claude Desktop**, **Cursor**, or any MCP-compatible AI assistant — no custom dashboard needed.

Simply add MergeMind to your MCP config and ask your AI assistant:

> *"Use MergeMind to ingest memory for `my-org/my-repo`."*  
> *"Use MergeMind to check PR #42 for any organizational memory violations."*

### MCP Tools Exposed

| Tool | Description |
|---|---|
| `ingest_repository_memory(repo_name)` | Fetches issues, PRs, and docs from a GitHub repo and builds the knowledge graph in Cognee. |
| `check_pr_for_memory_violations(repo_name, pr_number)` | Fetches the PR diff, queries the memory graph, and returns any violations found. |

---

## Installation & Setup

### Prerequisites
- Python 3.10+
- OpenAI API Key (for Cognee embeddings)
- Groq API Key (for fast LLM inference)
- GitHub Personal Access Token (for fetching repo data)

### 1. Clone & Install
```bash
git clone https://github.com/your-org/mergemind.git
cd mergemind
python -m venv venv

# On Windows:
venv\Scripts\activate
# On Mac/Linux:
source venv/bin/activate

pip install -e .
```

### 2. Environment Variables
Create a `.env` file in the root directory:
```env
OPENAI_API_KEY=your_openai_api_key
GROQ_API_KEY=your_groq_api_key
GITHUB_TOKEN=your_github_personal_access_token
```

### 3. Connect to Claude Desktop / Cursor
Add the following to your MCP client config file:
```json
{
  "mcpServers": {
    "mergemind": {
      "command": "python",
      "args": ["/path/to/mergemind/backend/mcp_server.py"]
    }
  }
}
```

---

## Architecture

```
GitHub Repo (PyGithub)
        │
        ▼
  Cognee Knowledge Graph  ◄─── Historical Memory (Issues, PRs, Decisions)
        │
        ▼
  Violation Detection LLM (Groq)
        │
        ▼
  MCP Tool Response ──► Claude Desktop / Cursor / Any MCP Client
```

- **Data Source:** PyGithub REST API
- **Memory Layer:** Cognee AI (Knowledge Graph + Vector Search)
- **LLM Inference:** Groq (fast) / OpenAI (fallback)
- **Interface:** MCP Server (stdio transport)

---

## Why MergeMind is Different

| Feature | GitHub Copilot / Claude | MergeMind |
|---|---|---|
| Code bug detection | ✅ | ❌ (not our job) |
| Syntax & logic review | ✅ | ❌ (not our job) |
| Knows your org's history | ❌ | ✅ |
| Flags business rule violations | ❌ | ✅ |
| Cites historical evidence | ❌ | ✅ |
| Works inside your IDE via MCP | ❌ | ✅ |
| Connects to any repo | ❌ | ✅ |

---

## Future Roadmap
- [ ] Auto-post review comments directly on GitHub PRs via webhook
- [ ] Cross-Repository Memory (flag when Backend changes break Frontend)
- [ ] Slack/Confluence document ingestion for richer memory
- [ ] Incident Prediction based on pattern matching
- [ ] Org-level memory dashboard

---

**Built with ❤️ for the Hackathon. Powered by [Cognee](https://cognee.ai) AI Memory.**
