<div align="center">

# 🧠 MergeMind

### *Your codebase changes. Your organizational memory shouldn't.*

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Cognee](https://img.shields.io/badge/Memory-Cognee_AI-7C3AED?style=for-the-badge)](https://cognee.ai)
[![Groq](https://img.shields.io/badge/LLM-Groq_LLaMA_3.3-F55036?style=for-the-badge)](https://groq.com)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com)
[![MCP](https://img.shields.io/badge/Protocol-MCP-000000?style=for-the-badge)](https://modelcontextprotocol.io)

**MergeMind is an AI Organizational Memory Guardian.** While GitHub Copilot and other AI tools review code for syntax and bugs, MergeMind does something fundamentally different — it remembers **why** your code was written a certain way, and blocks any PR that tries to undo it.

> ❌ Not _"this code has a bug."_
> ✅ _"This change violates Business Rule BR-12, which was established after the Q2 financial incident six months ago."_

</div>

---

## 📋 Table of Contents

- [The Problem](#-the-problem)
- [How It Works](#-how-it-works)
- [Architecture](#-architecture)
- [How MergeMind Uses Cognee](#-how-mergemind-uses-cognee)
- [Features](#-features)
- [Tech Stack](#-tech-stack)
- [Installation](#-installation--setup)
- [Running Locally](#-running-locally)
- [GitHub Webhook Setup](#-github-webhook-setup)
- [Bot Account Setup](#-bot-account-setup)
- [MCP Server (IDE Integration)](#-mcp-server-ide-integration)
- [Usage Guide](#-usage-guide)
- [Why MergeMind is Different](#-why-mergemind-is-different)

---

## 🔥 The Problem

Existing AI PR reviewers analyze code **in isolation**. They have no memory. They don't know:

- That the discount field must never exceed 50% because of a **past financial incident**.
- That API endpoint `/v1/users` was **deprecated** after a security review.
- That the auth flow must use JWT, per a **Q3 architecture decision**.

This organizational context lives in old issues, Slack threads, and people's heads — and it gets **violated silently in PRs every day**.

---

## 🔍 How It Works

```
1. INGEST   → MergeMind connects to your GitHub repo and reads closed issues,
               merged PRs, and architectural markdown docs.
               All of this is fed into a Cognee Knowledge Graph.

2. WATCH    → When a new PR is opened, GitHub sends a webhook to MergeMind.

3. RETRIEVE → MergeMind fetches the PR diff and queries the Cognee graph
               for relevant organizational rules and past decisions.

4. DETECT   → A Groq LLaMA-3 LLM acts as an "Organizational Memory Guardian".
               It ONLY speaks up when the diff DIRECTLY violates a rule.

5. ACT      → If a violation is found, MergeMind posts a detailed review comment
               on the PR, citing the exact historical source.
               If no violation is found, it stays completely silent.
```

---

## 🏗️ Architecture

<div align="center">

![MergeMind Architecture Diagram](docs/architecture.png)

</div>

MergeMind is built as three integrated systems that share a single Cognee memory core:

```
╔══════════════════════════════════════════════════════════════════════════╗
║                        MEMORY INGESTION PIPELINE                         ║
║                                                                           ║
║  GitHub Repo ──► [ Closed Issues + Merged PRs + Arch Docs ]              ║
║                              │                                             ║
║                              ▼  cognee.add() + cognee.cognify()           ║
║                    ┌─────────────────────┐                                ║
║                    │   COGNEE AI MEMORY  │  ◄── The Brain of MergeMind   ║
║                    │  Knowledge Graph +  │                                ║
║                    │   Vector Store      │                                ║
║                    └─────────────────────┘                                ║
╚══════════════════════════════════════════════════════════════════════════╝
                              │
                    ┌─────────┴──────────┐
                    │                    │
          ┌─────────▼──────┐   ┌────────▼────────┐
          │  WEBHOOK SERVER │   │    MCP SERVER   │
          │   (FastAPI)     │   │  (Claude/Cursor)│
          └────────┬────────┘   └─────────────────┘
                   │
         ┌─────────┴─────────┐
         │                   │
  ┌──────▼──────┐   ┌────────▼────────┐
  │  Fetch PR   │   │  Query Cognee   │
  │    Diff     │   │  for Rules      │
  └──────┬──────┘   └────────┬────────┘
         └─────────┬──────────┘
                   │
         ┌─────────▼─────────┐
         │ Groq LLaMA 3.3 70B│  ← "Organizational Memory Guardian"
         │  (Violation Check) │
         └─────────┬──────────┘
                   │
        ┌──────────┴───────────┐
        │                      │
  ┌─────▼──────┐       ┌───────▼───────┐
  │ 🚫 BLOCKED │       │ ✅ CLEAN      │
  │ PR Comment │       │  (Silent)     │
  └────────────┘       └───────────────┘
```

### 🟣 How MergeMind Uses Cognee

**Cognee is the beating heart of MergeMind.** Without it, MergeMind is just another LLM wrapper. With it, MergeMind becomes a living institutional memory that grows smarter every time your team merges a PR.

Here is exactly how each Cognee API is used across the codebase:

---

#### Step 1 — Ingesting Organizational Memory (`cognee.add` + `cognee.cognify`)

When you add a repository to MergeMind, it fetches all closed issues, merged PRs, and architectural markdown documents from GitHub. Each item is formatted into a rich semantic text chunk and passed to Cognee:

```python
# backend/memory/ingest.py

text_chunks = []

# Format GitHub closed issues → text
for issue in repo.get_issues(state="closed"):
    text_chunks.append(format_issue(issue))  # "Issue #18 — Discount cap incident..."

# Format merged PRs with comments and reviews → text
for pr in repo.get_pulls(state="closed"):
    if pr.merged:
        text_chunks.append(format_pr(pr))  # "PR #42 — Fix: reverted discount limit to 50%..."

# Fetch ARCHITECTURE.md, ADR docs, README → text
docs = fetch_markdown_docs(repo)
text_chunks.extend(docs)

# 🟣 Feed everything into Cognee
await cognee.add(text_chunks)

# 🟣 Build the Knowledge Graph — this is where the magic happens
await cognee.cognify()
```

`cognee.cognify()` doesn't just store text. It **extracts entities** (rules, incidents, endpoints, thresholds), **builds typed relationships** between them, and creates a **navigable Knowledge Graph** — something no plain vector database can do.

---

#### Step 2 — Two-Tier Memory Retrieval (`cognee.recall`)

When a PR is opened, MergeMind uses a two-tier retrieval strategy:

```python
# backend/memory/retrieve.py

async def retrieve_relevant_memory(pr_diff: str, repo_slug: str):

    # TIER 1 (Primary): Fetch architectural docs live from GitHub.
    # Always fresh — guarantees the LLM sees the latest rules.
    github_docs = _fetch_docs_from_github(repo_slug)

    # TIER 2 (Supplemental): Query Cognee for past incidents and PR decisions.
    # This is where Cognee's Knowledge Graph retrieves semantically related context.
    cognee_chunks = await cognee.recall(
        "all rules and decisions from past incidents and PRs"
    )

    # Deduplicate and combine — LLM gets the full picture
    return deduplicated(github_docs + cognee_chunks)
```

The critical insight: `cognee.recall()` doesn't just find text that *contains similar words*. Because Cognee built a Knowledge Graph during `cognify()`, it traverses **entity relationships** — so if the PR diff mentions `"discount"`, Cognee can retrieve the connected `"Q2 Incident #18"` node even if the word "discount" never appears in that document.

---

#### Step 3 — Continual Learning (Auto-Ingestion on Merge)

When a PR is merged on GitHub, MergeMind captures the entire discussion — the PR description, every comment, and every review — and injects it back into Cognee, creating a self-reinforcing memory loop:

```python
# backend/webhook.py — handle_pr_merged()

chunk = (
    f"[Historical PR #{pr_number} - Merged by {merged_by} on {merged_at}]\n"
    f"Title: {pr_title}\n"
    f"Description: {pr_body[:500]}\n"
    f"{comments_text}"   # Full discussion thread
)

# 🟣 The resolved PR becomes permanent organizational memory
await cognee.add([chunk])
await cognee.cognify()
```

This is the **self-learning loop**: Every merged PR makes MergeMind smarter. Over time, the Knowledge Graph grows to capture every decision, every override, every debate your team has had — and future PRs are checked against all of it.

---

#### Step 4 — Memory Reset (`cognee.prune`)

For clean testing or starting fresh, MergeMind exposes a one-click reset that uses Cognee's pruning API:

```python
# backend/webhook.py — reset_system()

await cognee.prune.prune_data()    # Wipes all ingested data
await cognee.prune.prune_system()  # Wipes the graph schema itself
```

---

#### Why Cognee, Not a Plain Vector DB?

| Aspect | Plain Vector DB (e.g. Pinecone, ChromaDB) | Cognee Knowledge Graph |
|---|---|---|
| Storage | Raw embedding vectors | Typed entities + relationships + embeddings |
| Retrieval | Nearest-neighbor similarity | Graph traversal + semantic similarity combined |
| Understands "caused by" | ❌ | ✅ (typed relationship edges) |
| Understands "resolved in" | ❌ | ✅ |
| Cross-entity reasoning | ❌ | ✅ |
| API simplicity | Complex setup | 3 calls: `add()`, `cognify()`, `recall()` |

With a plain vector DB, MergeMind would only catch violations where the PR diff and the rule document use *similar words*. With Cognee, it catches violations where the PR diff is *causally related* to a past incident — even across completely different terminology.

---


## ✨ Features

| Feature | Description |
|---|---|
| 🛡️ **Autonomous PR Guardian** | Automatically blocks PRs that violate organizational rules via GitHub webhooks |
| 🧠 **Cognee Knowledge Graph** | Persistent memory that learns from your org's issues, PRs, and decisions |
| 🔄 **Continual Learning** | When a PR is merged, its full discussion is ingested into memory for future context |
| 💬 **Bot Commands** | Developers type `@mergemind-bot run` to manually re-trigger analysis |
| 👀 **Reaction Acknowledgement** | Bot immediately reacts with 👀 to confirm it received the command |
| 🚦 **Anti-Spam Protection** | Will never post the same violation comment twice on the same PR |
| 🔓 **Human Override** | Reply `False Positive` on a PR to dismiss a violation — remembered permanently |
| 🗣️ **Chat with Violations** | Built-in Q&A chat to ask MergeMind *why* a rule was flagged |
| 📊 **Real-time Dashboard** | Live feed of PR activity, memory health score, and organizational knowledge viewer |
| 🔌 **MCP Server** | Ask Claude or Cursor to check PRs and explain rules directly from your IDE |
| 🔁 **Cross-Repo Memory** | Link multiple repos so a backend change can catch a frontend rule violation |
| 🗑️ **Reset Memory** | One-click reset of all memory and logs for clean testing |

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Memory Core** | [Cognee AI](https://cognee.ai) | Knowledge Graph + Vector Store for organizational memory |
| **LLM Inference** | [Groq](https://groq.com) LLaMA-3.3-70B | Lightning-fast violation detection |
| **GitHub Integration** | [PyGithub](https://pygithub.readthedocs.io) | Fetch issues, PRs, diffs, post comments |
| **API Server** | [FastAPI](https://fastapi.tiangolo.com) + Uvicorn | Webhook receiver and REST API |
| **IDE Integration** | [MCP Protocol](https://modelcontextprotocol.io) | Tool exposure to Claude Desktop, Cursor |
| **Embeddings** | OpenAI `text-embedding-3-small` | Semantic similarity for memory retrieval |
| **Frontend** | Vanilla HTML/CSS/JS | Real-time dashboard |
| **Tunnel** | localtunnel / ngrok | Expose local server to GitHub webhooks |

---

## 📦 Installation & Setup

### Prerequisites

- Python **3.10+**
- A **GitHub account** (and optionally a second account for the bot)
- API Keys for: **OpenAI**, **Groq**

### Step 1: Clone the Repository

```bash
git clone https://github.com/GouravPattnaik/MergeMind.git
cd MergeMind
```

### Step 2: Create a Virtual Environment

```bash
python -m venv .venv

# On Windows:
.venv\Scripts\activate

# On macOS/Linux:
source .venv/bin/activate
```

### Step 3: Install Dependencies

```bash
pip install -e .
```

Or using the requirements file:

```bash
pip install -r requirements.txt
```

### Step 4: Configure Environment Variables

Create a `.env` file in the project root:

```env
# OpenAI — used by Cognee for embeddings
OPENAI_API_KEY=sk-...
LLM_API_KEY=sk-...

# Groq — used for fast LLM violation detection
GROQ_API_KEY=gsk_...

# GitHub — use a bot account token for cleaner PR comments (see Bot Setup below)
GITHUB_TOKEN=ghp_...
```

---

## 🚀 Running Locally

### Start the Backend Server

```bash
python backend/webhook.py
```

The server starts on `http://localhost:8000`.

- **Dashboard:** Open `http://localhost:8000` in your browser
- **API Docs:** Open `http://localhost:8000/docs` for the FastAPI Swagger UI

### Expose to the Internet (Required for GitHub Webhooks)

GitHub needs a public URL to send webhook events. Use `localtunnel`:

```bash
# Install localtunnel (once)
npm install -g localtunnel

# Run the tunnel
npx localtunnel --port 8000
```

Copy the public URL it gives you (e.g. `https://xxxx.loca.lt`). You will use this in the webhook setup.

---

## 🔗 GitHub Webhook Setup

1. Go to your GitHub repository → **Settings** → **Webhooks** → **Add webhook**
2. Set **Payload URL** to: `https://YOUR_TUNNEL_URL/webhook`
3. Set **Content type** to: `application/json`
4. Under **Which events?** select **Let me select individual events** and check:
   - ✅ Pull requests
   - ✅ Issue comments
5. Click **Add webhook**

MergeMind will now automatically analyze every PR opened on this repository.

---

## 🤖 Bot Account Setup

To make comments appear as "MergeMind Bot" instead of your personal account:

1. Create a new free GitHub account (e.g. `mergemind-bot`)
2. On the bot account: **Settings → Developer settings → Personal access tokens → Tokens (classic)**
3. Generate a token with the **`repo`** scope checked
4. On your main account: go to the repository → **Settings → Collaborators → Add people** → add the bot's username (grant Write access)
5. Log into the bot account and **accept the collaborator invitation**
6. Replace `GITHUB_TOKEN` in your `.env` with the bot's token

Now all PR comments will officially appear from the bot account.

---

## 🔌 MCP Server (IDE Integration)

MergeMind is also a full **Model Context Protocol (MCP) Server**, allowing you to interact with it from Claude Desktop or Cursor.

### Claude Desktop Config (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "mergemind": {
      "command": "python",
      "args": ["C:/path/to/MergeMind/backend/mcp_server.py"]
    }
  }
}
```

### Available MCP Tools

| Tool | Description |
|---|---|
| `ingest_repository_memory(repo_name)` | Ingest all historical context from a GitHub repo into Cognee |
| `check_pr_for_memory_violations(repo_name, pr_number)` | Check a specific PR for rule violations |
| `explain_rule(repo_name, source)` | Get full context and history for a specific rule |
| `get_memory_health(repo_name)` | Get memory health score and rule count for a repository |

### Example IDE Prompt

> *"Use MergeMind to check PR #42 in `my-org/my-repo` for any memory violations."*

---

## 📖 Usage Guide

### Adding a Repository to the Dashboard

1. Open the dashboard at `http://localhost:8000`
2. Enter the repository slug in format `owner/repo` and click **Add Repository**
3. MergeMind will begin ingesting the repository's history immediately

### Triggering Analysis Manually

Type the following in any PR comment on GitHub:

```
@mergemind-bot run
```

MergeMind will:
1. React with 👀 to acknowledge the command
2. Re-analyze the latest PR diff
3. Post results (or a status update if already reported)

### Human Override (False Positive)

If MergeMind flags something incorrectly, reply to the PR thread with:

```
False Positive
```

or

```
/override
```

MergeMind will acknowledge your override, mark the PR as `CLEAN (OVERRIDDEN)` in the dashboard, and will **not** flag this rule again on the same PR even if you re-analyze.

### Resetting Memory

Click the **Reset Memory** button on the dashboard or call:

```bash
curl -X POST http://localhost:8000/api/reset
```

This wipes all Cognee graph data and local JSON logs for a clean start.

---

## 🆚 Why MergeMind is Different

Every AI code review tool on the market is looking at your code. **MergeMind is the only tool that looks at your organization's history.**

### The Competitive Landscape

| Tool | What it does | What it misses |
|---|---|---|
| **GitHub Copilot** | Autocomplete + inline code suggestions | No memory of your org's decisions. Happily suggests code that violates your rules. |
| **GitAgent** | Open-source specification & CLI for framework-agnostic agent definitions (Universal Format). Uses Git for CI/CD supervision of agent behavior/state. | Decouples agent definition from execution (LangChain, AutoGen, etc.), but focuses on *how* the agent is built and supervised, not on persisting your team's historical business decisions across PRs. |
| **CodeRabbit** | AI that reviews PRs for logic bugs, style, security | Stateless. Reviews each PR in isolation. Cannot flag "this was decided against in PR #42 last year." |
| **SonarQube / Snyk** | Static analysis for known vulnerabilities and code smells | Rule-based, not memory-based. You have to manually encode every rule as a policy. Cannot learn from your team's decisions. |
| **Dependabot** | Automated dependency version updates | Purely dependency-focused. Knows nothing about your architectural constraints. |
| **Linear / Jira AI** | Summarizes tickets and suggests task assignments | Lives in the project management layer, not in the PR review layer. |
| **Claude / ChatGPT** | Answers code questions with broad knowledge | Trained on public data only. Has zero knowledge of your team's private decisions, incidents, or documents. |

---

### 🎯 The Fundamental Difference

Every tool above is **stateless** — it looks at your code in a vacuum, with no memory of what came before.

MergeMind is **stateful** — it actively accumulates and queries organizational memory.

```
Traditional AI Code Review:
  PR Diff → LLM → "This code looks fine!"

MergeMind:
  PR Diff + [Org History from Cognee] → LLM → "This violates Rule from Incident #18 six months ago!"
```

---

### 🔑 The Three Unique Properties of MergeMind

**1. Organizational Memory, Not Code Memory**
MergeMind doesn't review code quality. It enforces *decisions*. When your team decides "we will never exceed a 50% discount again after the Q2 incident", that decision gets ingested into Cognee. Every future PR is then checked against that decision — forever.

**2. Cognee Knowledge Graph — Not Just a Vector Store**
Most RAG-based tools use a flat vector database. They find the closest embeddings and pass them to the LLM. Cognee goes further: it builds a **Knowledge Graph** with typed relationships between entities. This means MergeMind understands that `"discount > 50%"` relates to `"Q2 financial incident"` relates to `"Issue #18"` — capturing the full causal chain, not just semantic similarity.

**3. Self-Learning from PRs**
When a PR is merged, MergeMind automatically ingests the PR description, the discussion thread, and any False Positive overrides into the Cognee graph. This creates a **continuously growing institutional memory** — the more your team uses it, the smarter it gets. GitAgent, Copilot, and CodeRabbit reset to zero every time.

---

### 📊 Full Feature Comparison

| Feature | GitHub Copilot | GitAgent | CodeRabbit | SonarQube | **MergeMind** |
|---|:---:|:---:|:---:|:---:|:---:|
| Code bug detection | ✅ | ✅ | ✅ | ✅ | ❌ (not our job) |
| Syntax & style review | ✅ | ✅ | ✅ | ✅ | ❌ (not our job) |
| Knows your org's incident history | ❌ | ❌ | ❌ | ❌ | ✅ |
| Flags business rule violations | ❌ | ❌ | ❌ | Partial | ✅ |
| Cites historical evidence in comments | ❌ | ❌ | ❌ | ❌ | ✅ |
| Learns from merged PRs automatically | ❌ | ❌ | ❌ | ❌ | ✅ |
| Human False Positive override with memory | ❌ | ❌ | ❌ | ❌ | ✅ |
| Knowledge Graph (not just vector search) | ❌ | ❌ | ❌ | ❌ | ✅ |
| Works inside your IDE via MCP | ❌ | Partial | ❌ | ❌ | ✅ |
| Cross-repository rule enforcement | ❌ | ❌ | ❌ | ❌ | ✅ |
| Real-time PR dashboard | ❌ | ❌ | ❌ | ✅ | ✅ |
| Works on any public or private GitHub repo | ✅ | ✅ | ✅ | ✅ | ✅ |

---

## 📁 Project Structure

```
MergeMind/
├── backend/
│   ├── webhook.py          # FastAPI server — webhook receiver + REST API + dashboard
│   ├── mcp_server.py       # MCP Protocol server for Claude/Cursor integration
│   ├── pr_chat.py          # Conversational chat engine scoped to PR violations
│   ├── docs_watcher.py     # Background watcher for doc freshness
│   └── memory/
│       ├── ingest.py       # GitHub data fetcher + Cognee ingestion pipeline
│       ├── retrieve.py     # Two-tier retrieval: GitHub docs + Cognee graph
│       ├── detect.py       # Groq LLM-based violation detection
│       ├── pr_analyzer.py  # Smart diff analysis (doc-only vs code-only)
│       ├── cross_repo.py   # Cross-repository memory linking
│       └── freshness.py    # Rule freshness and staleness tracking
├── frontend/
│   ├── index.html          # Dashboard UI
│   └── app.js              # Dashboard logic
├── .env                    # Environment variables (not committed)
├── pyproject.toml          # Package definition
├── requirements.txt        # Python dependencies
└── README.md
```

---

<div align="center">

**Built with ❤️ for the Cognee Hackathon**

Powered by **[Cognee AI Memory](https://cognee.ai)** · **[Groq](https://groq.com)** · **[FastAPI](https://fastapi.tiangolo.com)** · **[MCP Protocol](https://modelcontextprotocol.io)**

</div>
