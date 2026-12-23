import streamlit as st
from dotenv import load_dotenv
import os

from utils import extract_text_from_pdf

# Load secret keys from the .env file into this program
load_dotenv()

# Basic page settings (must be the first Streamlit command)
st.set_page_config(
    page_title="AI English Quiz Generator",
    page_icon="📄",
    layout="centered",
)

st.title("📄 AI English Quiz Generator")
st.write(
    "Turn your English PDF lessons into quizzes — **Reading**, **Vocabulary** "
    "and **Grammar** — for levels **A1–C1**."
)

# --- Stage 2: upload a PDF and extract its text -----------------------------
st.subheader("1. Upload your study notes (PDF)")

uploaded_file = st.file_uploader("Choose a PDF file", type=["pdf"])

if uploaded_file is not None:
    with st.spinner("Reading the PDF..."):
        text, page_count = extract_text_from_pdf(uploaded_file.getvalue())

    if not text.strip():
        st.warning(
            "No text could be read from this PDF. It may be a scanned image "
            "(a picture of pages) instead of real text."
        )
    else:
        st.success(f"Loaded **{uploaded_file.name}** — {page_count} page(s), {len(text):,} characters.")

        with st.expander("Preview extracted text", expanded=False):
            st.text_area("Extracted text", value=text, height=300)

        # Keep the text around so the quiz can be generated from it.
        st.session_state["pdf_text"] = text

        # If the PDF changed, clear any old quiz/level from a previous file.
        if st.session_state.get("_last_text") != text:
            st.session_state["_last_text"] = text
            st.session_state["quiz"] = None
            st.session_state["detected_level"] = None

# --- Stage 3: set up and generate an English lesson quiz --------------------
pdf_text = st.session_state.get("pdf_text")

if pdf_text:
    from quiz_generator import LEVELS, SECTIONS, detect_level, generate_quiz

    st.subheader("2. Set up your English quiz")

    # --- CEFR level (A1-C1): auto-detect with manual override ---
    st.markdown("**CEFR level**")
    if st.button("Detect level 🔍"):
        with st.spinner("Checking the level of the text..."):
            try:
                detected = detect_level(pdf_text)
                st.session_state["detected_level"] = detected
                # Bump the widget key so the selectbox jumps to the new level.
                st.session_state["level_version"] = st.session_state.get("level_version", 0) + 1
                st.rerun()
            except Exception as exc:
                st.error(f"Could not detect the level: {exc}")

    detected_level = st.session_state.get("detected_level")
    if detected_level in LEVELS:
        st.caption(f"Detected level: **{detected_level}** — you can change it below.")
    else:
        st.caption("Click **Detect level** to estimate it, or choose one below.")

    default_level = detected_level if detected_level in LEVELS else "B1"
    level_version = st.session_state.get("level_version", 0)
    level = st.selectbox(
        "Level",
        LEVELS,
        index=LEVELS.index(default_level),
        key=f"level_{level_version}",
    )

    # --- Sections to include ---
    st.markdown("**Quiz sections**")
    selected_sections = []
    section_cols = st.columns(len(SECTIONS))
    for col, section in zip(section_cols, SECTIONS):
        with col:
            if st.checkbox(section, value=True, key=f"section_{section}"):
                selected_sections.append(section)

    questions_per_section = st.slider(
        "Questions per section", min_value=2, max_value=10, value=3
    )

    if st.button("Generate quiz ✨", type="primary"):
        if not selected_sections:
            st.warning("Pick at least one section (Reading, Vocabulary or Grammar).")
        else:
            with st.spinner("Asking the AI to write your quiz..."):
                try:
                    quiz = generate_quiz(
                        pdf_text, level, selected_sections, questions_per_section
                    )
                    st.session_state["quiz"] = quiz
                except Exception as exc:  # show a friendly message instead of crashing
                    st.error(f"Could not generate the quiz: {exc}")

    quiz = st.session_state.get("quiz")
    if quiz:
        st.success(f"Generated a **{quiz['level']}** English quiz. Preview:")
        for section, data in quiz["sections"].items():
            st.markdown(f"### {section}")
            if data.get("passage"):
                st.write(data["passage"])
            if not data["questions"]:
                st.warning("No usable questions were returned for this section.")
            for i, q in enumerate(data["questions"], start=1):
                st.markdown(f"**Q{i}. {q['question']}**")
                for j, option in enumerate(q["options"]):
                    marker = "✅" if j == q["correct_index"] else "⬜"
                    st.markdown(f"{marker} {option}")
                if q.get("explanation"):
                    st.caption(f"Explanation: {q['explanation']}")
                st.divider()

# --- Small setup check in the sidebar ---------------------------------------
with st.sidebar:
    st.header("Setup check")
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        try:
            key = str(st.secrets.get("DEEPSEEK_API_KEY", "")).strip()
        except Exception:
            key = ""
    if key and key != "PASTE_YOUR_KEY_HERE":
        st.success("DeepSeek API key found ✅")
    else:
        st.warning("No API key found. Add DEEPSEEK_API_KEY to .env (local) or Secrets (deployed).")
