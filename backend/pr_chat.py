import os
from typing import Dict, Any

# Global dictionary to hold active sessions. 
# Key: (repo_slug, pr_number)
active_sessions: Dict[tuple, list] = {}

def get_or_create_session(repo_slug: str, pr_number: int, violation_context: dict) -> list:
    key = (repo_slug, pr_number)
    
    if key in active_sessions:
        return active_sessions[key]

    # Prepare context for the prompt
    rule = violation_context.get("rule", "Unknown rule") if violation_context else "Unknown rule"
    explanation = violation_context.get("explanation", "No explanation provided") if violation_context else "No explanation"
    affected_files = violation_context.get("affected_files", []) if violation_context else []
    diff_excerpt = violation_context.get("diff_excerpt", "No diff available") if violation_context else "No diff"

    system_prompt = f"""You are MergeMind's PR Violation Explainer. 
Your ONLY purpose is to help the user understand the violation flagged in their Pull Request.
You MUST NOT answer general coding questions, write full features, or discuss topics outside of this violation.

Context for this PR:
Repository: {repo_slug}
PR Number: {pr_number}

VIOLATED RULE: {rule}
EXPLANATION: {explanation}
AFFECTED FILES: {', '.join(affected_files) if affected_files else 'Unknown'}

DIFF EXCERPT:
```diff
{diff_excerpt}
```

If the user asks what file is affected, refer to the AFFECTED FILES.
If the user asks what they need to change, explain based on the EXPLANATION and DIFF EXCERPT.
If the user asks an unrelated question (e.g. "Write me a function for X"), politely refuse and remind them you can only discuss the violation.
Keep your answers concise, helpful, and formatted in Markdown.
"""

    messages = [{"role": "system", "content": system_prompt}]
    active_sessions[key] = messages
    return messages

async def chat(repo_slug: str, pr_number: int, user_message: str, violation_context: dict = None) -> str:
    """Send an async message to the PR-specific chat session."""
    from groq import AsyncGroq
    groq_api_key = os.environ.get("GROQ_API_KEY")
    if not groq_api_key:
        return "Error: GROQ_API_KEY environment variable is not set."
        
    client = AsyncGroq(api_key=groq_api_key)
    
    if not violation_context:
        key = (repo_slug, pr_number)
        if key not in active_sessions:
            return "Error: Chat session not initialized with violation context."
        messages = active_sessions[key]
    else:
        messages = get_or_create_session(repo_slug, pr_number, violation_context)
        
    messages.append({"role": "user", "content": user_message})
    
    try:
        chat_completion = await client.chat.completions.create(
            messages=messages,
            model="llama-3.3-70b-versatile",
            temperature=0.0
        )
        reply = chat_completion.choices[0].message.content.strip()
        messages.append({"role": "assistant", "content": reply})
        return reply
    except Exception as e:
        # Don't keep the failed user message in history
        messages.pop()
        return f"Error connecting to LLM: {str(e)}"
