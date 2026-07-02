# MergeMind Testing Guide

This guide walks you through the practical steps to test the MergeMind MCP Server and the Autonomous Webhook Guardian.

## Phase 1: Environment & Mock Repo Setup

1. **Configure `.env`**
   Ensure your `d:\MergeMind\.env` file has the following keys:
   - `OPENAI_API_KEY`: Required by Cognee for embeddings.
   - `GROQ_API_KEY`: Required for Llama 3.3 70B inference.
   - `GITHUB_TOKEN`: A Personal Access Token with read/write access to pull requests.

2. **Prepare a Mock GitHub Repository**
   You can push the `ShopKeeper_Auto` mock repository to GitHub (e.g., `your-username/ShopKeeper_Auto`).
   - The repository comes pre-loaded with an `ARCHITECTURE.md` file that sets two business rules: using JWT for auth and capping discounts at 50%.
   - (Optional) Create a closed issue simulating a past incident to give MergeMind more historical context.

---

## Phase 2: Testing the MCP Server (Interactive)

1. **Configure Claude Desktop**
   Open your Claude Desktop configuration file (usually `%APPDATA%\Claude\claude_desktop_config.json` on Windows).
   Add the MergeMind MCP server:
   ```json
   {
     "mcpServers": {
       "mergemind": {
         "command": "d:\\MergeMind\\.venv\\Scripts\\python.exe",
         "args": ["d:\\MergeMind\\backend\\mcp_server.py"]
       }
     }
   }
   ```
   *Make sure the paths match your local setup.*

2. **Run the Demo Script in Claude**
   Restart Claude Desktop, ensure the tool icon appears, and run through these prompts:
   - **Ingest:** *"Use the ingest tool to ingest the repository memory for `your-username/ShopKeeper_Auto`"*
   - **Summarize:** *"What memory did you learn about that repository? Give me a summary using the summary tool."*
   - **Check PR:** Open a dummy PR in GitHub that changes the discount cap to `0.80`, then tell Claude: *"Check PR #<your-pr-number> in `your-username/ShopKeeper_Auto` for memory violations."*

---

## Phase 3: Testing the Webhook (Autonomous Guardian)

1. **Start the Webhook Server**
   Run the FastAPI server locally:
   ```powershell
   d:\MergeMind\.venv\Scripts\activate
   python d:\MergeMind\backend\webhook.py
   ```
   The server will run on `http://0.0.0.0:8000`.

2. **Expose with ngrok**
   In a separate terminal, expose the local port:
   ```powershell
   ngrok http 8000
   ```
   Copy the generated HTTPS URL (e.g., `https://1234-abcd.ngrok-free.app`).

3. **Configure the GitHub Webhook**
   - Go to your test repository settings on GitHub.
   - Navigate to **Webhooks** > **Add webhook**.
   - **Payload URL:** Your ngrok URL + `/webhook` (e.g., `https://1234-abcd.ngrok-free.app/webhook`).
   - **Content type:** `application/json`.
   - **Events:** Choose "Let me select individual events" and check only **Pull requests**.
   - Save the webhook.

4. **Trigger the Guardian**
   Open a new Pull Request in the test repository containing a code change that violates the established memory (like changing the discount to 80%). The webhook will trigger immediately, run the detection pipeline, and post a review comment on your PR blocking the bad change!
