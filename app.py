import streamlit as st
from dotenv import load_dotenv
import os

from utils import extract_text_from_pdf

# Load secret keys from the .env file into this program
load_dotenv()

# Basic page settings (must be the first Streamlit command)
st.set_page_config(
    page_title="AI Quiz Generator from PDF",
    page_icon="📄",
    layout="centered",
)

st.title("📄 AI Quiz Generator from PDF")
st.write("Welcome! This app will turn your PDF study notes into quizzes.")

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

# --- Stage 3: generate quiz questions with DeepSeek -------------------------
pdf_text = st.session_state.get("pdf_text")

if pdf_text:
    st.subheader("2. Generate your quiz")

    col1, col2 = st.columns(2)
    with col1:
        num_questions = st.slider("Number of questions", min_value=3, max_value=15, value=5)
    with col2:
        difficulty = st.selectbox("Difficulty", ["Easy", "Medium", "Hard"], index=1)

    if st.button("Generate quiz ✨", type="primary"):
        with st.spinner("Asking the AI to write your quiz..."):
            try:
                from quiz_generator import generate_quiz

                questions = generate_quiz(pdf_text, num_questions, difficulty)
                st.session_state["questions"] = questions
                if not questions:
                    st.error("The AI did not return any usable questions. Please try again.")
            except Exception as exc:  # show a friendly message instead of crashing
                st.error(f"Could not generate the quiz: {exc}")

    questions = st.session_state.get("questions")
    if questions:
        st.success(f"Generated {len(questions)} question(s). Preview:")
        for i, q in enumerate(questions, start=1):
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
