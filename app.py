import os

import streamlit as st
from dotenv import load_dotenv

import auth
from utils import extract_text_from_pdf

# Load secret keys from the .env file into this program
load_dotenv()

# Basic page settings (must be the first Streamlit command)
st.set_page_config(
    page_title="AI English Quiz Generator",
    page_icon="📄",
    layout="centered",
)

# Make sure the database exists (and create an admin from env/secrets if set).
auth.init_db()
auth.ensure_admin()

LEVELS = ["A1", "A2", "B1", "B2", "C1"]
# Order: Vocabulary -> Grammar -> Reading -> Writing (optional).
SECTIONS = ["Vocabulary", "Grammar", "Reading", "Writing"]
OPTIONAL_SECTIONS = {"Writing"}


def _get_api_key() -> str:
    key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    if not key:
        try:
            key = str(st.secrets.get("DEEPSEEK_API_KEY", "")).strip()
        except Exception:
            key = ""
    return key


def _app_base_url() -> str:
    """Try to discover the app's base URL (e.g. https://<app>.streamlit.app)."""
    try:
        headers = st.context.headers
        host = headers.get("host") or headers.get("Host")
        proto = (
            headers.get("x-forwarded-proto")
            or headers.get("X-Forwarded-Proto")
            or "https"
        )
        if host:
            return f"{proto}://{host}"
    except Exception:
        pass
    return ""


def _quiz_link(quiz_id: int) -> str:
    """Build a shareable link that opens a specific quiz."""
    base = _app_base_url()
    suffix = f"/?quiz={quiz_id}"
    return f"{base}{suffix}" if base else suffix


def _render_quiz_links(owner=None):
    """Show copyable shareable links for saved quizzes."""
    quizzes = auth.list_quizzes()
    if owner:
        quizzes = [q for q in quizzes if q["owner"] == owner]
    if not quizzes:
        return
    st.markdown("**Shareable quiz links** (copy and send to students):")
    for q in quizzes:
        st.markdown(f"**#{q['id']} — {q['title']}** ({q['level']})")
        st.code(_quiz_link(q["id"]), language=None)


def _render_quiz_editor(user, show_all=False):
    """Let an instructor/admin edit a saved quiz and add missing sections."""
    from quiz_generator import generate_section

    quizzes = auth.list_quizzes()
    if not show_all:
        quizzes = [q for q in quizzes if q["owner"] == user["username"]]
    if not quizzes:
        st.info("No quizzes to edit yet.")
        return

    options = {f"#{q['id']} — {q['title']} ({q['level']})": q["id"] for q in quizzes}
    choice = st.selectbox("Quiz to edit", list(options.keys()), key="edit_quiz_select")
    quiz = auth.get_quiz(options[choice])
    data = quiz["data"]
    sections = data.get("sections", {})

    st.markdown(
        f"**Sections currently in this quiz:** {', '.join(sections.keys()) or '(none)'}"
    )

    new_title = st.text_input(
        "Title", value=quiz["title"], key=f"edit_title_{quiz['id']}"
    )
    new_level = st.selectbox(
        "Level",
        LEVELS,
        index=LEVELS.index(quiz["level"]) if quiz["level"] in LEVELS else 2,
        key=f"edit_level_{quiz['id']}",
    )

    to_remove = st.multiselect(
        "Remove sections (optional)", list(sections.keys()), key=f"edit_remove_{quiz['id']}"
    )

    missing = [s for s in SECTIONS if s not in sections]
    if missing:
        to_add = st.multiselect(
            "Add sections with AI (optional)", missing, key=f"edit_add_{quiz['id']}"
        )
        per_section = st.slider(
            "Questions per added section",
            min_value=2,
            max_value=10,
            value=3,
            key=f"edit_add_count_{quiz['id']}",
        )
    else:
        to_add = []
        per_section = 3
        st.caption("This quiz already has every section.")

    if st.button("Save changes", type="primary", key=f"edit_save_{quiz['id']}"):
        for s in to_remove:
            sections.pop(s, None)
        for s in to_add:
            with st.spinner(f"Generating the {s} section..."):
                try:
                    sections[s] = generate_section(
                        {"level": new_level, "sections": sections},
                        s,
                        new_level,
                        per_section,
                    )
                except Exception as exc:
                    st.error(f"Could not generate the {s} section: {exc}")
        data["sections"] = {s: sections[s] for s in SECTIONS if s in sections}
        auth.update_quiz(quiz["id"], title=new_title, level=new_level, data=data)
        st.success("Quiz updated ✅")
        st.rerun()


# --- Login --------------------------------------------------------------------
def render_login():
    st.title("📄 AI English Quiz Generator")
    st.write("Sign in to continue.")

    if auth.count_admins() == 0:
        st.subheader("First-time setup: create the admin account")
        st.caption(
            "This is the app owner account. Instructors get their accounts from the admin."
        )
        with st.form("setup_admin"):
            username = st.text_input("Admin username")
            display = st.text_input("Display name", value="Administrator")
            password = st.text_input("Password", type="password")
            confirm = st.text_input("Confirm password", type="password")
            ok = st.form_submit_button("Create admin account", type="primary")
        if ok:
            if not username or not password:
                st.error("Username and password are required.")
            elif password != confirm:
                st.error("Passwords do not match.")
            else:
                try:
                    auth.create_user(username, password, "admin", display_name=display)
                    st.success("Admin account created. You can log in now.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        return

    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        ok = st.form_submit_button("Log in", type="primary")

    if ok:
        user = auth.authenticate(username, password)
        if user:
            st.session_state["user"] = user
            st.rerun()
        else:
            st.error("Wrong username or password.")

    st.caption(
        "Students: your account is created by your instructor. "
        "Instructors: contact the admin to get an instructor account."
    )


def render_sidebar(user):
    with st.sidebar:
        st.header("Account")
        st.write(f"👤 **{user['display_name']}**")
        st.caption(f"Role: {user['role'].title()} · `{user['username']}`")
        if st.button("Log out"):
            st.session_state.pop("user", None)
            st.rerun()
        st.divider()
        st.subheader("Setup check")
        key = _get_api_key()
        if key and key != "PASTE_YOUR_KEY_HERE":
            st.success("DeepSeek API key found ✅")
        else:
            st.warning("No API key found. Add DEEPSEEK_API_KEY to .env or Secrets.")


# --- Shared quiz generator (instructors + admins) -----------------------------
def _render_generator(user):
    from quiz_generator import detect_level, generate_quiz

    st.markdown(
        "Upload an English lesson PDF, then generate a quiz to save for students."
    )

    uploaded = st.file_uploader("Choose a PDF file", type=["pdf"], key="gen_pdf")
    if uploaded is None:
        return

    with st.spinner("Reading the PDF..."):
        text, page_count = extract_text_from_pdf(uploaded.getvalue())

    if not text.strip():
        st.warning(
            "No text could be read from this PDF. It may be a scanned image "
            "(a picture of pages) instead of real text."
        )
        return

    st.success(
        f"Loaded **{uploaded.name}** — {page_count} page(s), {len(text):,} characters."
    )

    if st.session_state.get("_gen_last_text") != text:
        st.session_state["_gen_last_text"] = text
        st.session_state["gen_detected_level"] = None

    if st.button("Detect level 🔍"):
        with st.spinner("Checking the level of the text..."):
            try:
                detected = detect_level(text)
                st.session_state["gen_detected_level"] = detected
                st.session_state["gen_level_version"] = (
                    st.session_state.get("gen_level_version", 0) + 1
                )
                st.rerun()
            except Exception as exc:
                st.error(f"Could not detect the level: {exc}")

    detected = st.session_state.get("gen_detected_level")
    if detected in LEVELS:
        st.caption(f"Detected level: **{detected}** — you can change it below.")
    default_level = detected if detected in LEVELS else "B1"
    version = st.session_state.get("gen_level_version", 0)
    level = st.selectbox(
        "Level", LEVELS, index=LEVELS.index(default_level), key=f"gen_level_{version}"
    )

    selected_sections = []
    cols = st.columns(len(SECTIONS))
    for col, section in zip(cols, SECTIONS):
        with col:
            default_on = section not in OPTIONAL_SECTIONS
            if st.checkbox(section, value=default_on, key=f"gen_section_{section}"):
                selected_sections.append(section)
    st.caption(
        "Writing is optional and is graded by DeepSeek "
        "(lenient for A1–B2, strict for C1)."
    )

    questions_per_section = st.slider(
        "Questions per section", min_value=2, max_value=10, value=3
    )
    title = st.text_input("Quiz title", value=uploaded.name.rsplit(".", 1)[0])

    if st.button("Generate & save quiz ✨", type="primary"):
        if not selected_sections:
            st.warning("Pick at least one section.")
            return
        with st.spinner("Asking the AI to write your quiz..."):
            try:
                quiz = generate_quiz(text, level, selected_sections, questions_per_section)
                quiz_id = auth.save_quiz(title, user["username"], quiz["level"], quiz)
                st.success(
                    f"Saved quiz **#{quiz_id} – {title}** ({quiz['level']}). "
                    "Students can now take it."
                )
                with st.expander("Preview (answers shown)"):
                    _render_quiz_preview(quiz)
            except Exception as exc:
                st.error(f"Could not generate the quiz: {exc}")


def _render_quiz_preview(quiz):
    for section, data in quiz["sections"].items():
        st.markdown(f"### {section}")
        if data.get("passage"):
            st.write(data["passage"])
        for i, q in enumerate(data.get("questions", []), start=1):
            st.markdown(f"**Q{i}. {q['question']}**")
            for j, option in enumerate(q["options"]):
                marker = "✅" if j == q["correct_index"] else "⬜"
                st.markdown(f"{marker} {option}")
            if q.get("explanation"):
                st.caption(f"Explanation: {q['explanation']}")
            st.divider()
        for i, prompt in enumerate(data.get("prompts", []), start=1):
            st.markdown(f"**Writing task {i}:** {prompt}")
            st.caption("Graded by DeepSeek when the student submits.")
            st.divider()


# --- Admin page ---------------------------------------------------------------
def render_admin_page(user):
    st.title("🛠️ Admin panel")
    tab_instructor, tab_users, tab_generator, tab_edit = st.tabs(
        ["Create instructor", "Manage users", "Create quiz", "Edit quiz"]
    )

    with tab_instructor:
        st.markdown("Create a teacher (instructor) account. Share the login with them.")
        with st.form("create_instructor"):
            username = st.text_input("Instructor username")
            display = st.text_input("Display name")
            password = st.text_input("Temporary password", type="password")
            ok = st.form_submit_button("Create instructor", type="primary")
        if ok:
            try:
                auth.create_user(
                    username,
                    password,
                    "instructor",
                    display_name=display,
                    created_by=user["username"],
                )
                st.success(f"Instructor account '{username.lower()}' created.")
            except ValueError as exc:
                st.error(str(exc))

    with tab_users:
        users = auth.list_users()
        st.dataframe(
            [
                {
                    "username": u["username"],
                    "role": u["role"],
                    "name": u["display_name"],
                    "created_by": u["created_by"],
                    "created_at": u["created_at"],
                }
                for u in users
            ],
            use_container_width=True,
        )
        others = [u["username"] for u in users if u["username"] != user["username"]]
        if others:
            st.markdown("**Delete an account**")
            target = st.selectbox("Account", others)
            if st.button("Delete account"):
                auth.delete_user(target)
                st.success(f"Deleted '{target}'.")
                st.rerun()

    with tab_generator:
        _render_generator(user)
        st.divider()
        _render_quiz_links()

    with tab_edit:
        _render_quiz_editor(user, show_all=True)


# --- Instructor page ----------------------------------------------------------
def render_instructor_page(user):
    st.title("👩‍🏫 Instructor panel")
    tab_students, tab_quiz, tab_edit, tab_results = st.tabs(
        ["Student accounts", "Create quiz", "Edit quiz", "Results"]
    )

    with tab_students:
        st.markdown(
            "Paste one student name per line (or upload a CSV). "
            "Accounts are created automatically."
        )
        names_text = st.text_area("Student names (one per line)", height=160)
        csv_file = st.file_uploader(
            "...or upload a CSV of names", type=["csv"], key="student_csv"
        )
        default_password = st.text_input(
            "Optional shared password (leave blank to auto-generate)", type="password"
        )

        names = []
        if csv_file is not None:
            raw = csv_file.getvalue().decode("utf-8", errors="ignore")
            names.extend(line.strip().split(",")[0] for line in raw.splitlines())
        if names_text.strip():
            names.extend(line.strip() for line in names_text.splitlines())

        if st.button("Create student accounts", type="primary"):
            created = auth.create_students_from_names(
                [n for n in names if n.strip()],
                created_by=user["username"],
                default_password=(default_password.strip() or None),
            )
            if created:
                st.success(f"Created {len(created)} student account(s). Share these logins:")
                st.dataframe(created, use_container_width=True)
            else:
                st.warning("No names found. Paste at least one name above.")

        students = auth.list_users(role="student", created_by=user["username"])
        if students:
            st.markdown("**Your students**")
            st.dataframe(
                [
                    {
                        "name": s["display_name"],
                        "username": s["username"],
                        "created_at": s["created_at"],
                    }
                    for s in students
                ],
                use_container_width=True,
            )

    with tab_quiz:
        _render_generator(user)
        st.divider()
        _render_quiz_links(user["username"])

    with tab_edit:
        _render_quiz_editor(user)

    with tab_results:
        attempts = auth.list_attempts()
        if attempts:
            st.dataframe(
                [
                    {
                        "quiz": a["quiz_title"],
                        "student": a["student"],
                        "score": f"{a['score']}/{a['total']}",
                        "when": a["created_at"],
                    }
                    for a in attempts
                ],
                use_container_width=True,
            )
        else:
            st.info("No attempts yet.")


# --- Student page (interactive quiz) -----------------------------------------
def render_student_page(user):
    st.title("🎓 Take a quiz")
    quizzes = auth.list_quizzes()
    if not quizzes:
        st.info("No quizzes yet. Wait for your instructor to publish one.")
    else:
        options = {f"#{q['id']} — {q['title']} ({q['level']})": q["id"] for q in quizzes}
        quiz_ids = [q["id"] for q in quizzes]

        # Deep link support: ...?quiz=<id> jumps straight to that quiz.
        requested = st.query_params.get("quiz")
        if requested and st.session_state.get("_applied_quiz_param") != requested:
            try:
                requested_id = int(requested)
            except (TypeError, ValueError):
                requested_id = None
            if requested_id in quiz_ids:
                label = next(lbl for lbl, qid in options.items() if qid == requested_id)
                st.session_state["student_quiz_select"] = label
            st.session_state["_applied_quiz_param"] = requested

        choice = st.selectbox("Choose a quiz", list(options.keys()), key="student_quiz_select")
        quiz = auth.get_quiz(options[choice])
        st.markdown(f"### {quiz['title']}")
        st.caption(f"Level: {quiz['level']}")

        from quiz_generator import grade_writing

        data = quiz["data"]
        mcq_answers = {}
        writing_answers = {}

        with st.form(f"quiz_form_{quiz['id']}"):
            for section, sdata in data["sections"].items():
                st.markdown(f"#### {section}")
                if sdata.get("passage"):
                    st.info(sdata["passage"])
                for i, q in enumerate(sdata.get("questions", [])):
                    st.markdown(f"**Q{i + 1}. {q['question']}**")
                    mcq_answers[f"{section}:{i}"] = st.radio(
                        "Choose one:",
                        q["options"],
                        index=None,
                        key=f"ans_{quiz['id']}_{section}_{i}",
                        label_visibility="collapsed",
                    )
                for i, prompt in enumerate(sdata.get("prompts", [])):
                    st.markdown(f"**Writing task {i + 1}:** {prompt}")
                    writing_answers[f"{section}:{i}"] = st.text_area(
                        "Your answer",
                        key=f"write_{quiz['id']}_{section}_{i}",
                        height=160,
                    )
            submitted = st.form_submit_button("Submit answers", type="primary")

        if submitted:
            # --- Multiple-choice grading ---
            mcq_total = 0
            mcq_score = 0
            mcq_feedback = []
            for section, sdata in data["sections"].items():
                for i, q in enumerate(sdata.get("questions", [])):
                    mcq_total += 1
                    chosen_text = mcq_answers.get(f"{section}:{i}")
                    is_correct = chosen_text == q["options"][q["correct_index"]]
                    if is_correct:
                        mcq_score += 1
                    mcq_feedback.append((section, i, q, chosen_text, is_correct))

            # --- Writing graded by DeepSeek (lenient for A1-B2, strict for C1) ---
            writing_results = []
            pass_mark = 7 if quiz["level"] == "C1" else 5
            for section, sdata in data["sections"].items():
                for i, prompt in enumerate(sdata.get("prompts", [])):
                    answer_text = writing_answers.get(f"{section}:{i}") or ""
                    try:
                        grade = grade_writing(prompt, answer_text, quiz["level"])
                    except Exception as exc:
                        grade = {"score": 0, "feedback": f"Could not grade: {exc}"}
                    writing_results.append(
                        {
                            "section": section,
                            "i": i,
                            "prompt": prompt,
                            "answer": answer_text,
                            "grade": grade,
                            "passed": grade["score"] >= pass_mark,
                        }
                    )

            total = mcq_total + len(writing_results)
            score = mcq_score + sum(1 for r in writing_results if r["passed"])
            auth.save_attempt(
                quiz["id"],
                user["username"],
                {"mcq": mcq_answers, "writing": writing_answers},
                score,
                total,
            )

            summary = f"Multiple-choice: **{mcq_score}/{mcq_total}**"
            if writing_results:
                wsum = sum(r["grade"]["score"] for r in writing_results)
                summary += f" · Writing: **{wsum}/{10 * len(writing_results)}**"
            st.success(summary)

            st.markdown("### Review your answers (correct answers revealed)")
            for section, i, q, chosen_text, is_correct in mcq_feedback:
                st.markdown(f"**{section} · Q{i + 1}. {q['question']}**")
                if chosen_text is None:
                    st.error("You did not answer this question.")
                elif is_correct:
                    st.success(f"Your answer: {chosen_text} ✅ Correct!")
                else:
                    st.error(f"Your answer: {chosen_text} ❌")
                st.info(f"Correct answer: **{q['options'][q['correct_index']]}**")
                if q.get("explanation"):
                    st.caption(f"Why: {q['explanation']}")
                st.divider()

            for r in writing_results:
                st.markdown(
                    f"**{r['section']} · Writing task {r['i'] + 1}:** {r['prompt']}"
                )
                st.caption(f"Your answer: {r['answer'] or '(blank)'}")
                st.info(f"DeepSeek score: **{r['grade']['score']}/10**")
                if r["grade"]["feedback"]:
                    st.success(f"Feedback: {r['grade']['feedback']}")
                st.divider()

    attempts = auth.list_attempts(student=user["username"])
    if attempts:
        st.markdown("### My previous attempts")
        st.dataframe(
            [
                {
                    "quiz": a["quiz_title"],
                    "score": f"{a['score']}/{a['total']}",
                    "when": a["created_at"],
                }
                for a in attempts
            ],
            use_container_width=True,
        )


# --- Router -------------------------------------------------------------------
if "user" not in st.session_state:
    render_login()
    st.stop()

current_user = st.session_state["user"]
render_sidebar(current_user)

if current_user["role"] == "admin":
    render_admin_page(current_user)
elif current_user["role"] == "instructor":
    render_instructor_page(current_user)
else:
    render_student_page(current_user)
