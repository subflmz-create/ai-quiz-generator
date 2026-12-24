"""Generate multiple-choice quiz questions from study text using DeepSeek."""

import json
import os

from openai import OpenAI

# DeepSeek uses an OpenAI-compatible API.
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"

# Keep the prompt a reasonable size so we don't send the whole book at once.
MAX_TEXT_CHARS = 12000

# CEFR levels the app supports.
LEVELS = ["A1", "A2", "B1", "B2", "C1"]

# Quiz sections in display/generation order.
# "Writing" is optional (instructors choose whether to include it).
SECTIONS = ["Vocabulary", "Grammar", "Reading", "Writing"]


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


def _chat_json(client: OpenAI, system_prompt: str, user_prompt: str) -> dict:
    """Call DeepSeek and parse its JSON-object reply."""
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
    return json.loads(raw)


def _parse_questions(data: dict) -> list:
    """Return only well-formed multiple-choice questions so the UI never crashes."""
    valid = []
    for q in data.get("questions", []):
        options = q.get("options", [])
        correct = q.get("correct_index")
        if (
            isinstance(q.get("question"), str)
            and isinstance(options, list)
            and len(options) == 4
            and isinstance(correct, int)
            and 0 <= correct < 4
        ):
            item = {
                "question": q["question"],
                "options": [str(o) for o in options],
                "correct_index": correct,
                "explanation": q.get("explanation", ""),
            }
            if isinstance(q.get("section"), str) and q["section"].strip():
                item["section"] = q["section"].strip()
            valid.append(item)
    return valid


def detect_level(text: str) -> str:
    """Estimate the CEFR level (A1-C1) of the given English text."""
    if not text.strip():
        return "B1"

    client = _get_client()
    system_prompt = (
        "You are an English language teaching expert. Estimate the CEFR level "
        "(A1, A2, B1, B2 or C1) of the text the user provides. "
        "Reply with valid JSON only, no extra words."
    )
    user_prompt = f"""
Estimate the CEFR level of this English text.
Return JSON in exactly this shape: {{"level": "B1"}}

Text:
\"\"\"
{text[:MAX_TEXT_CHARS]}
\"\"\"
"""
    data = _chat_json(client, system_prompt, user_prompt)
    level = str(data.get("level", "")).strip().upper()
    return level if level in LEVELS else "B1"


def _generate_section(
    client: OpenAI, section: str, text: str, level: str, num_questions: int
) -> dict:
    """Generate one quiz section (Vocabulary, Grammar, Reading or Writing)."""
    if section == "Writing":
        return _generate_writing(client, text, level)
    if section == "Reading":
        if level == "C1":
            task = (
                "Write a full-length C1 reading text in the form of an essay or an article "
                "(roughly 250-350 words). Start with a short title, then write 3-5 separate "
                "paragraphs (introduction, body paragraphs, conclusion) with a BLANK LINE "
                "between each paragraph. Never return the text as one single block. "
                "Then write comprehension questions that cover the main idea, key details, "
                "inference, vocabulary in context, and the writer's tone/attitude. "
                'Put the whole text (title + paragraphs) in the "passage" key.'
            )
        else:
            task = (
                "Write a short reading passage (3-6 sentences) at the target CEFR level, "
                'then write comprehension questions about it. Put the passage in a "passage" key.'
            )
    elif section == "Vocabulary":
        task = (
            "Write vocabulary questions about words/phrases that appear in the text "
            "(meaning, synonyms, or usage in context)."
        )
    else:  # Grammar
        task = (
            "Write grammar questions based on the grammar patterns in the text "
            "(choose the correct form, verb tense, prepositions, etc.)."
        )

    system_prompt = (
        "You are an English language teacher writing a quiz for students. "
        "Always reply with valid JSON only, no extra words."
    )
    user_prompt = f"""
Create {num_questions} multiple-choice questions for the "{section}" section of an English quiz.
Target CEFR level: {level}.
{task}

Rules:
- Each question must have exactly 4 answer options.
- Exactly one option is correct.
- "correct_index" is the 0-based index of the correct option.
- Add a short "explanation" for why the correct answer is right.
- Use English suitable for level {level}.
- Return JSON in exactly this shape:
{{
  "passage": "string (only for Reading; otherwise empty)",
  "questions": [
    {{
      "question": "string",
      "options": ["string", "string", "string", "string"],
      "correct_index": 0,
      "explanation": "string"
    }}
  ]
}}

Source text:
\"\"\"
{text[:MAX_TEXT_CHARS]}
\"\"\"
"""
    data = _chat_json(client, system_prompt, user_prompt)
    return {
        "passage": str(data.get("passage", "") or "").strip(),
        "questions": _parse_questions(data),
    }


def _generate_writing(client: OpenAI, text: str, level: str) -> dict:
    """Generate one short writing task for the optional Writing section."""
    system_prompt = (
        "You are an English language teacher writing a short writing task for "
        "students. Always reply with valid JSON only, no extra words."
    )
    user_prompt = f"""
Create 1 short writing task for an English learner at CEFR level {level},
based on the source text below.
Return JSON in exactly this shape:
{{"prompts": ["string"]}}

Source text:
\"\"\"
{text[:MAX_TEXT_CHARS]}
\"\"\"
"""
    data = _chat_json(client, system_prompt, user_prompt)
    prompts = data.get("prompts", [])
    if isinstance(prompts, str):
        prompts = [prompts]
    prompts = [str(p).strip() for p in prompts if str(p).strip()]
    return {"passage": "", "prompts": prompts[:1]}


def grade_writing(prompt: str, answer: str, level: str) -> dict:
    """Grade a student's written answer with DeepSeek.

    Grading is encouraging/lenient for A1-B2 and strict for C1.
    Returns {"score": 0-10, "feedback": str}.
    """
    client = _get_client()
    if level == "C1":
        leniency = (
            "Be STRICT and demanding. Hold a high C1 standard for grammar, "
            "vocabulary range, coherence and accuracy."
        )
    else:
        leniency = (
            "Be encouraging and LENIENT. Focus on whether the student got their "
            "message across. Do not heavily penalise small grammar, spelling or "
            "punctuation mistakes, and give generous partial credit."
        )

    system_prompt = (
        "You are an English teacher grading a student's writing. "
        "Always reply with valid JSON only, no extra words."
    )
    user_prompt = f"""
Grade the student's writing answer below.
Target CEFR level: {level}.
{leniency}

Return JSON in exactly this shape:
{{"score": 0, "feedback": "short, helpful, friendly advice"}}
"score" must be an integer from 0 to 10.

Writing prompt:
\"\"\"
{prompt}
\"\"\"

Student's answer:
\"\"\"
{answer[:4000]}
\"\"\"
"""
    data = _chat_json(client, system_prompt, user_prompt)
    try:
        score = int(round(float(data.get("score", 0))))
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(10, score))
    return {"score": score, "feedback": str(data.get("feedback", "")).strip()}


def generate_quiz(
    text: str,
    level: str = "B1",
    sections=None,
    questions_per_section: int = 3,
):
    """Generate an English quiz split into Reading, Vocabulary and Grammar.

    Returns a dict shaped like:
        {
            "level": "B1",
            "sections": {
                "Reading": {"passage": "...", "questions": [...]},
                "Vocabulary": {"passage": "", "questions": [...]},
                "Grammar": {"passage": "", "questions": [...]},
            }
        }
    Each question is: {question, options[4], correct_index, explanation}.
    """
    if not text.strip():
        return {"level": level, "sections": {}}

    if sections is None:
        sections = SECTIONS
    sections = [s for s in sections if s in SECTIONS]
    if level not in LEVELS:
        level = "B1"

    client = _get_client()
    result = {"level": level, "sections": {}}
    for section in sections:
        result["sections"][section] = _generate_section(
            client, section, text, level, questions_per_section
        )
    return result


def quiz_to_context(quiz: dict) -> str:
    """Flatten a saved quiz's content into plain text for generating new sections."""
    parts = []
    for data in quiz.get("sections", {}).values():
        if data.get("passage"):
            parts.append(data["passage"])
        for q in data.get("questions", []):
            parts.append(q.get("question", ""))
            for option in q.get("options", []):
                parts.append(str(option))
            if q.get("explanation"):
                parts.append(q["explanation"])
        for prompt in data.get("prompts", []):
            parts.append(str(prompt))
    return "\n".join(p for p in parts if p)[:MAX_TEXT_CHARS]


def generate_section(
    quiz: dict, section: str, level: str = None, num_questions: int = 3
) -> dict:
    """Generate one new section for an existing quiz using its content as context."""
    if section not in SECTIONS:
        raise ValueError(f"Unknown section: {section}")
    level = level or quiz.get("level", "B1")
    if level not in LEVELS:
        level = "B1"
    context = quiz_to_context(quiz).strip() or "General English lesson material."
    client = _get_client()
    return _generate_section(client, section, context, level, num_questions)


def _chunk_text(text: str, size: int = 6000) -> list:
    """Split text into paragraphs-based chunks of roughly `size` characters."""
    blocks = text.split("\n\n")
    chunks = []
    cur = ""
    for block in blocks:
        if len(cur) + len(block) + 2 > size and cur:
            chunks.append(cur)
            cur = block
        else:
            cur = (cur + "\n\n" + block) if cur else block
    if cur:
        chunks.append(cur)
    return chunks or [text[:size]]


def extract_questions_from_text(text: str, level: str = "B1") -> list:
    """Extract multiple-choice questions from raw text (e.g. a question-bank PDF).

    Uses DeepSeek and processes the text in chunks. Returns a list of question
    dicts: {question, options[4], correct_index, explanation, section?}.
    """
    if not text.strip():
        return []
    if level not in LEVELS:
        level = "B1"
    client = _get_client()
    system_prompt = (
        "You extract multiple-choice questions from study text. A correct answer may "
        "be marked with a symbol or an answer key. Always reply with valid JSON only."
    )
    questions = []
    for chunk in _chunk_text(text, 6000):
        user_prompt = f"""
Extract all multiple-choice questions found in the text below.
Target CEFR level: {level}.
Return JSON in exactly this shape:
{{"questions": [{{"question": "...", "options": ["...", "...", "...", "..."], "correct_index": 0, "explanation": "...", "section": "Vocabulary"}}]}}
Rules:
- If a question has fewer than 4 options, add plausible wrong options.
- If the correct answer is not marked, choose the most likely correct answer.
- "section" should be one of Vocabulary, Grammar, Reading, Writing if it is clear, else omit.
- Only include real questions that appear in the text.

Text:
\"\"\"
{chunk}
\"\"\"
"""
        data = _chat_json(client, system_prompt, user_prompt)
        questions.extend(_parse_questions(data))
    return questions
