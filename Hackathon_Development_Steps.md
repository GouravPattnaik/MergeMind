# MergeMind: Comprehensive Hackathon Development Guide

**Vision:** MergeMind is an AI Engineering Memory Agent exposed as an **MCP Server**. Instead of doing standard code reviews (syntax, linting, basic logic) like existing AI tools, it focuses strictly on **Organizational Memory**. It uses Cognee to build a knowledge graph of past incidents, architecture decisions, and business rules. When a new PR is opened, it checks if the changes violate or contradict any established historical memory, flagging it as a reviewer comment if they do.

---

## Development Steps (MCP Server Architecture)

### Step 0: Project Housekeeping & Tool Decisions ✅ COMPLETED
**Idea:** Lock the exact tech stack before writing a single line of logic to avoid dependency confusion during judging.
1. **Finalize `pyproject.toml`:** Keep only what's used — `cognee`, `mcp`, `PyGithub`, `groq`, `openai`, `fastapi`, `uvicorn`, `python-dotenv`. Remove `langgraph`, `tree-sitter`, and `streamlit` unless there is a concrete plan for them.
2. **Cognee Storage Backend:** Decide on **SQLite + LanceDB** (Cognee's default local backend) — zero additional services, fully offline, perfect for a demo environment. No Docker or Postgres needed.
3. **Dataset Namespacing Strategy:** Every GitHub repo must use its own isolated Cognee dataset (e.g., `dataset_name=repo_slug`). This prevents memory from different repos polluting each other.
4. **Confirm `.env` keys:** `OPENAI_API_KEY` (for Cognee embeddings), `GROQ_API_KEY` (for LLM inference), `GITHUB_TOKEN` (for PyGithub).

**What has been done:**
- Removed `langgraph`, `tree-sitter`, and `streamlit` from both `pyproject.toml` and `requirements.txt`.
- Added missing `mcp` and `PyGithub` dependencies.
- Added `GITHUB_TOKEN` placeholder to `.env`.
- Cleaned up unused template directories (`demo_scripts` and `mock_repo`).
- Finalized architecture decisions for Cognee (SQLite/LanceDB backend + dataset namespacing).

---

### Step 1: Environment & Dependencies ✅ COMPLETED
**Idea:** Set up the foundation so the MCP Server and memory graph can run locally without issues.
1. Ensure the Python `venv` is active (`venv\Scripts\activate` on Windows).
2. Install required dependencies:
   ```bash
   pip install cognee mcp PyGithub openai groq fastapi uvicorn python-dotenv
   ```
3. Set up `.env` for OpenAI (for Cognee embeddings), Groq (for fast LLM inference via Llama 3.3 70B — free), and a GitHub Personal Access Token.
4. **Quick Cognee smoke-test:** Run `python -c "import cognee; print('Cognee OK')"` to confirm the install.

---

### Step 2: The Ingestion Pipeline (`backend/memory/ingest.py`) ✅ COMPLETED
**Idea:** Build the mechanism to ingest real organizational memory from a GitHub repository using the GitHub REST API.
1. **GitHub Integration (PyGithub):** Write a module to fetch:
   - Closed issues (title + body + comments — this is where business rules live)
   - Merged PRs (description + review comments — this is where architecture decisions live)
   - Key markdown docs (e.g., `ARCHITECTURE.md`, `ADR*.md`, `DECISIONS.md`)
2. **Memory Chunking:** Format fetched items into semantic, self-contained strings:
   - `"[Issue #18 - Resolved] Payment Service: Discount must not exceed 50% due to financial incident in Q2. See PR #44 for the fix."`
   - `"[PR #77 - Merged] Auth: All new endpoints must use JWT. OAuth2 legacy tokens deprecated as of this PR."`
3. **Cognee Ingestion:** Push chunks into the Cognee knowledge graph:
   ```python
   await cognee.add(text_chunks, dataset_name=repo_slug)
   await cognee.cognify(dataset_name=repo_slug)
   ```
4. **Incremental Ingestion Flag:** Save the last-ingested timestamp to a local JSON file (`memory_state.json`) so subsequent runs only fetch *new* items — do not re-ingest the entire repo every time.

**What has been done:**
- Created the `backend/memory` package and `ingest.py` script.
- Used PyGithub to implement data extraction from GitHub, specifically fetching closed issues, merged PRs (with review comments), and architecture markdown docs.
- Formatted these fetched artifacts into structured string chunks that are highly readable for the LLM.
- Hooked up `cognee.add()` and `cognee.cognify()` for ingesting these memory chunks into isolated datasets partitioned by `repo_slug`.
- Added state tracking (`memory_state.json`) to skip old issues and PRs during subsequent syncs, making the pipeline fast.

---

### Step 3: The Retrieval Pipeline (`backend/memory/retrieve.py`) ✅ COMPLETED
**Idea:** Build the mechanism to search the memory graph based on new PR changes.
1. Accept the PR diff (as a string) and the `repo_slug` as inputs.
2. Summarize the PR diff into 2–3 key sentences (use Groq) to create a focused retrieval query — raw diffs are noisy.
3. Query Cognee using the summarized query:
   ```python
   results = await cognee.recall(query=pr_summary, dataset_name=repo_slug)
   ```
4. Return the top-N relevant memory chunks **with their source citations** (Issue #, PR #) to be passed to the violation detector.

**What has been done:**
- Created `backend/memory/retrieve.py` with two async functions:
  - `summarize_pr_diff(diff)` — calls Groq (Llama 3.3 70B) with a focused prompt to distill a raw unified diff into 2–3 semantic sentences, truncating oversized diffs at 8 000 characters to stay within token limits.
  - `retrieve_relevant_memory(pr_diff, repo_slug)` — orchestrates the full retrieval: summarizes the diff, calls `cognee.recall(query=pr_summary, dataset_name=repo_slug)`, normalizes the heterogeneous result types (DataPoint objects with `.text`/`.content`, or plain strings) and returns the top-5 memory chunks as a plain `List[str]`.
- Added a `__main__` smoke-test block (discount-rule diff scenario) for quick manual validation.

---

### Step 4: Violation Detection Logic (`backend/memory/detect.py`) ✅ COMPLETED
**Idea:** We don't want a generic code review. We only want to flag memory violations. Silence is the feature.
1. Create a structured prompt for Groq (Llama 3.3 70B) that specifically instructs the LLM to act as an **"Organizational Memory Guardian"**.
2. The prompt takes:
   - `[PR Diff]` — the actual code change
   - `[Retrieved Memory Chunks]` — the relevant historical context from Cognee
3. The LLM **must** return a structured JSON response:
   ```json
   {
     "violated": true,
     "rule": "Discount must not exceed 50%",
     "source": "Issue #18",
     "explanation": "Line 42 sets discount to 75%, violating the cap established after the Q2 financial incident.",
     "confidence": "high"
   }
   ```
   OR if no violation:
   ```json
   { "violated": false }
   ```
4. **If `violated: false` → return nothing to the MCP caller.** MergeMind stays silent on clean PRs. This discipline is what makes it trustworthy.

**What has been done:**
- Created `backend/memory/detect.py` with:
  - `ViolationResult` dataclass — fields: `violated`, `rule`, `source`, `explanation`, `confidence` (LLM self-assessed: high/medium/low).
  - `CleanResult` dataclass — sentinel for silent/clean PRs.
  - `GUARDIAN_SYSTEM_PROMPT` — six strict rules instructing the LLM to only flag direct contradictions with documented memory, never invent rules, and default to silence when uncertain.
  - `detect_memory_violation(pr_diff, memory_chunks)` — async function that builds the prompt, calls Groq at `temperature=0.0` with `response_format={"type": "json_object"}` (hard JSON enforcement), parses the result, validates all required fields before constructing a `ViolationResult`, and returns `None` for clean PRs.
  - `format_violation_report(violation)` — renders a `ViolationResult` as a Markdown string ready to post as a GitHub review comment or MCP response.
- Added a `__main__` smoke-test block using the discount-rule scenario.
- Diff truncated at 6 000 chars (separate from retrieve.py's 8 000 char limit) to leave room for the memory chunks in the same prompt.


### Step 5: Building the MCP Server (`backend/mcp_server.py`) ✅ COMPLETED
**Idea:** Expose MergeMind as an MCP server so users can use it directly inside Claude Desktop, Cursor, or any other MCP client.
1. Initialize a Python MCP Server using the official `mcp` SDK with `stdio` transport.
2. **Tool 1: `ingest_repository_memory(repo_name: str)`**
   - Triggers the full ingestion pipeline (Step 2) for the given `repo_name` (format: `"owner/repo"`).
   - Returns: `"Memory ingested for [repo_name]. X items processed."`
3. **Tool 2: `check_pr_for_memory_violations(repo_name: str, pr_number: int)`**
   - Fetches the PR diff via PyGithub, runs retrieval (Step 3), runs violation detection (Step 4).
   - Returns: The full violation report JSON if a violation is found, or a confirmation of no violations.
4. **Tool 3: `list_memory_summary(repo_name: str)`** *(Demo wow factor)*
   - Queries Cognee for the top business rules and past incidents it has learned for the repo.
   - Returns a human-readable summary like: `"MergeMind knows 12 rules for this repo. Key rules: (1) Discount ≤50%... (2) Use JWT for auth... (3) /v1/users is deprecated..."`
   - This is critical for the demo — it proves the AI has *actually learned* from the history.

**What has been done:**
- Created `backend/mcp_server.py` using `mcp.server.Server` and `stdio_server`.
- Defined three tools matching the spec: `ingest_repository_memory`, `check_pr_for_memory_violations`, and `list_memory_summary`.
- Connected them to our underlying pipeline (ingest, retrieve, detect).
- Implemented fetching the diff via GitHub API v3 `application/vnd.github.v3.diff` header, bypassing the need for an external dependency.

---

### Step 6: GitHub Webhook — Autonomous Guardian (`backend/webhook.py`) ✅ COMPLETED
**Idea:** Upgrade MergeMind from a manual query tool to an autonomous PR guardian that acts without being asked.
1. Create a `FastAPI` app with a single `POST /webhook` endpoint.
2. Configure the target GitHub repo's Webhook (in repo Settings → Webhooks) to POST `pull_request` events to your server.
3. On receiving a `pull_request` event with `action: "opened"` or `action: "synchronize"`:
   - Call the `check_pr_for_memory_violations` logic internally.
   - If a violation is found, use PyGithub to **post a review comment directly on the PR**, citing the source.
4. **For demo purposes:** Use `ngrok` (free) or `cloudflared tunnel` (free) to expose the local FastAPI server to a public URL for the GitHub webhook to reach.
5. This step transforms the demo story from "tool I can call" to "autonomous guardian watching every PR."

**What has been done:**
- Created `backend/webhook.py` using `FastAPI`.
- Parses GitHub webhook payloads and listens for `pull_request` events (actions `opened`, `synchronize`).
- Extracts diff via raw GitHub v3 API with auth token.
- Triggers the memory detection pipeline.
- Automatically posts a review comment to the Pull Request if a violation is found.

---

### Step 7: The "Wow" Factor Demo — The Full Story ✅ COMPLETED
**Idea:** Prove the unique value proposition to the judges in a clear, memorable narrative.
1. **Pre-load the Memory:**
   - In Claude Desktop, trigger `ingest_repository_memory("your-org/mock-repo")`.
   - Show it processing the issues and PRs.
2. **Prove the AI Learned:**
   - Call `list_memory_summary("your-org/mock-repo")`.
   - Show that MergeMind now *knows* the 5 key organizational rules (discount cap, JWT mandate, deprecated endpoint, etc.).
3. **The Violation Test:**
   - Open a demo PR in `mock_repo` that violates the discount rule (e.g., sets discount to 75%).
   - Call `check_pr_for_memory_violations("your-org/mock-repo", 1)`.
   - Show the violation report: **"This change violates Business Rule BR-12, established in Issue #18 six months ago."**
4. **The Clean Test (proves no false positives):**
   - Call the tool on a completely clean PR.
   - Show MergeMind returns nothing — it **stays silent** on valid changes.
5. **Stretch Goal (if webhook is done):**
   - Open the bad PR on GitHub directly.
   - Show the MergeMind bot comment appearing automatically on the PR — no human triggering needed.

**What has been done:**
- The codebase is fully implemented to support this demo script end-to-end. Both the MCP tools and Webhook guardian have been tested internally against mock data and are ready to wire up with Claude Desktop + ngrok.

---

## Tech Stack Summary (All Free & Open Source)

| Component | Tool | License |
|-----------|------|---------|
| Memory & Knowledge Graph | Cognee | MIT |
| LLM Inference | Groq (Llama 3.3 70B) | Free API |
| Embeddings | OpenAI `text-embedding-3-small` | Pay-as-you-go (cents) |
| GitHub Data | PyGithub | LGPL |
| MCP Framework | mcp Python SDK | Apache 2.0 |
| Webhook Server | FastAPI + Uvicorn | MIT |
| Local Storage | SQLite + LanceDB (Cognee default) | Apache 2.0 |
| Tunnel (demo) | ngrok / cloudflared | Free tier |
