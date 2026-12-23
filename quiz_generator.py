"""Generate multiple-choice quiz questions from study text using DeepSeek."""

import json
import os

from openai import OpenAI

# DeepSeek uses an OpenAI-compatible API.
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"

# Keep the prompt a reasonable size so we don't send the whole book at once.
MAX_TEXT_CHARS = 12000


def _get_api_key() -> str:
    """Find the DeepSeek API key.

    Locally it comes from the .env file (via os.getenv). When deployed on
    Streamlit Community Cloud it comes from the app's Secrets (st.secrets).
    """
    try:
        import streamlit as st

        secret = st.secrets.get("DEEPSEEK_API_KEY", "")
        if secret:
            return str(secret).strip()
    except Exception:
        pass
    return os.getenv("DEEPSEEK_API_KEY", "").strip()


def _get_client() -> OpenAI:
    """Create a DeepSeek client using the key from .env or Streamlit Secrets."""
    api_key = _get_api_key()
    if not api_key or api_key == "PASTE_YOUR_KEY_HERE":
        raise ValueError(
            "DEEPSEEK_API_KEY is missing. Add your key to .env (locally) "
            "or to the app's Secrets (when deployed)."
        )
    return OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)


def generate_quiz(text: str, num_questions: int = 5, difficulty: str = "Medium"):
    """Generate multiple-choice questions from the given study text.

    Returns a list of questions, each shaped like:
        {
            "question": "...",
            "options": ["...", "...", "...", "..."],
            "correct_index": 0,
            "explanation": "..."
        }
    """
    if not text.strip():
        return []

    client = _get_client()

    system_prompt = (
        "You are a helpful teacher that writes multiple-choice quiz questions "
        "based ONLY on the study text the user provides. "
        "Always reply with valid JSON only, no extra words."
    )

    user_prompt = f"""
Create {num_questions} multiple-choice questions of {difficulty} difficulty from the study text below.

Rules:
- Each question must have exactly 4 answer options.
- Exactly one option is correct.
- "correct_index" is the 0-based index of the correct option.
- Add a short "explanation" for why the correct answer is right.
- Return JSON in exactly this shape:
{{
  "questions": [
    {{
      "question": "string",
      "options": ["string", "string", "string", "string"],
      "correct_index": 0,
      "explanation": "string"
    }}
  ]
}}

Study text:
\"\"\"
{text[:MAX_TEXT_CHARS]}
\"\"\"
"""

    response = client.chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.7,
    )

    raw = response.choices[0].message.content or "{}"
    data = json.loads(raw)
    questions = data.get("questions", [])

    # Keep only well-formed questions so the UI never crashes later.
    valid = []
    for q in questions:
        options = q.get("options", [])
        correct = q.get("correct_index")
        if (
            isinstance(q.get("question"), str)
            and isinstance(options, list)
            and len(options) == 4
            and isinstance(correct, int)
            and 0 <= correct < 4
        ):
            valid.append(
                {
                    "question": q["question"],
                    "options": options,
                    "correct_index": correct,
                    "explanation": q.get("explanation", ""),
                }
            )

    return valid
