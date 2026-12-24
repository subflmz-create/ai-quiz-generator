import os
import random
from datetime import datetime, timedelta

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


def _parse_deadline(text):
    """Parse a stored deadline string ('YYYY-MM-DD HH:MM') into a datetime."""
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(text).strip(), fmt)
        except ValueError:
            continue
    return None


def _format_reading_passage(text):
    """Turn a reading passage into separate Markdown paragraphs (one per line)."""
    lines = [ln.strip() for ln in str(text or "").replace("\r\n", "\n").split("\n")]
    lines = [ln for ln in lines if ln]
    return "\n\n".join(lines)


def _set_quiz_guards(disable_copy: bool, disable_tab: bool, quiz_id=None):
    """Inject browser-side guards (block copy, detect tab switches/fullscreen exit).

    Runs JS inside a zero-height components iframe that reaches into the parent
    Streamlit document (same-origin) to block copying, detect tab switching and
    fullscreen exit. After more than 2 violations the quiz is auto-submitted.
    """
    import streamlit.components.v1 as components

    js = """
<script>
(function() {
  var win = window.parent;
  var doc = win.document;
  var DISABLE_COPY = __DISABLE_COPY__;
  var DISABLE_TAB = __DISABLE_TAB__;
  var QUIZ_ID = "__QUIZ_ID__";
  try {
    // Reset counters when the student opens a different quiz.
    if (win.__quizGuardQuizId !== QUIZ_ID) {
      win.__quizGuardQuizId = QUIZ_ID;
      win.__quizTabSwitchCount = 0;
      win.__quizAutoSubmitted = false;
      win.__quizLastViolationAt = 0;
      win.__quizWasFullscreen = false;
    }

    // --- Copy / selection blocking ---
    var blockEvents = ['copy','cut','contextmenu','selectstart','dragstart'];
    if (win.__quizCopyHandler) {
      blockEvents.forEach(function(ev) { doc.removeEventListener(ev, win.__quizCopyHandler, true); });
    }
    if (DISABLE_COPY) {
      win.__quizCopyHandler = function(e) { e.preventDefault(); return false; };
      blockEvents.forEach(function(ev) { doc.addEventListener(ev, win.__quizCopyHandler, true); });
      doc.body.style.userSelect = 'none';
      doc.body.style.webkitUserSelect = 'none';
    } else {
      doc.body.style.userSelect = 'auto';
      doc.body.style.webkitUserSelect = 'auto';
    }

    // --- Remove old handlers ---
    if (win.__quizTabHandler) {
      doc.removeEventListener('visibilitychange', win.__quizTabHandler);
      win.__quizTabHandler = null;
    }
    if (win.__quizFsHandler) {
      doc.removeEventListener('fullscreenchange', win.__quizFsHandler);
      doc.removeEventListener('webkitfullscreenchange', win.__quizFsHandler);
      win.__quizFsHandler = null;
    }
    if (win.__quizFsBtnRef && win.__quizFsBtnClick) {
      try { win.__quizFsBtnRef.removeEventListener('click', win.__quizFsBtnClick); } catch (e) {}
      win.__quizFsBtnRef = null;
      win.__quizFsBtnClick = null;
    }
    if (win.__quizAutoSubmitTimer) {
      clearTimeout(win.__quizAutoSubmitTimer);
      win.__quizAutoSubmitTimer = null;
    }
    if (win.__quizTimerInterval) {
      clearInterval(win.__quizTimerInterval);
      win.__quizTimerInterval = null;
    }

    var warn = doc.getElementById('quiz-tab-warning');
    function findSubmitButton() {
      var buttons = doc.querySelectorAll('button');
      for (var i = 0; i < buttons.length; i++) {
        var txt = (buttons[i].innerText || buttons[i].textContent || '');
        if (txt.indexOf('Submit answers') !== -1) { return buttons[i]; }
      }
      return null;
    }
    function showBanner(text) {
      var w = doc.getElementById('quiz-tab-warning');
      if (w) { w.textContent = text; w.style.display = 'block'; }
    }
    function recordViolation() {
      var now = Date.now();
      if (now - (win.__quizLastViolationAt || 0) < 1200) { return; }
      win.__quizLastViolationAt = now;
      win.__quizTabSwitchCount = (win.__quizTabSwitchCount || 0) + 1;
      try { win.sessionStorage.setItem('quiz_tab_switches', win.__quizTabSwitchCount); } catch (e) {}
    }
    function onReturn() {
      if (doc.hidden) { return; }
      if (win.__quizTabSwitchCount > 2 && !win.__quizAutoSubmitted) {
        win.__quizAutoSubmitted = true;
        showBanner('Too many tab switches - your quiz is being submitted automatically.');
        var btn = findSubmitButton();
        if (btn) { win.__quizAutoSubmitTimer = setTimeout(function() { btn.click(); }, 300); }
      } else if (win.__quizTabSwitchCount > 0) {
        showBanner('Tab switching is disabled for this quiz. Please stay on this tab.');
      }
    }
    function ensureBanner() {
      if (!doc.getElementById('quiz-tab-warning')) {
        var el = doc.createElement('div');
        el.id = 'quiz-tab-warning';
        el.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#b91c1c;color:#fff;padding:10px;text-align:center;font-family:sans-serif;display:none;';
        el.textContent = 'Tab switching is disabled for this quiz. Please stay on this tab.';
        doc.body.appendChild(el);
      }
    }
    function requestFs() {
      var el = doc.documentElement;
      try {
        if (el.requestFullscreen) { el.requestFullscreen(); }
        else if (el.webkitRequestFullscreen) { el.webkitRequestFullscreen(); }
      } catch (e) {}
    }

    if (DISABLE_TAB) {
      ensureBanner();
      win.__quizWasFullscreen = !!doc.fullscreenElement;
      win.__quizTabHandler = function() {
        if (doc.hidden) { recordViolation(); }
        else { onReturn(); }
      };
      win.__quizFsHandler = function() {
        var isFs = !!(doc.fullscreenElement || doc.webkitFullscreenElement);
        if (win.__quizWasFullscreen && !isFs) { recordViolation(); }
        win.__quizWasFullscreen = isFs;
        if (!doc.hidden) { onReturn(); }
      };
      doc.addEventListener('visibilitychange', win.__quizTabHandler);
      doc.addEventListener('fullscreenchange', win.__quizFsHandler);
      doc.addEventListener('webkitfullscreenchange', win.__quizFsHandler);

      // Attach the "Enter Fullscreen" button handler (retry until it exists).
      var tries = 0;
      (function attachFsButton() {
        var buttons = doc.querySelectorAll('button');
        var target = null;
        for (var i = 0; i < buttons.length; i++) {
          var txt = (buttons[i].innerText || buttons[i].textContent || '');
          if (txt.indexOf('Enter Fullscreen') !== -1) { target = buttons[i]; break; }
        }
        if (target) {
          win.__quizFsBtnRef = target;
          win.__quizFsBtnClick = requestFs;
          target.addEventListener('click', requestFs);
        } else if (tries < 25) {
          tries += 1;
          setTimeout(attachFsButton, 300);
        }
      })();
    } else if (warn) {
      warn.style.display = 'none';
    }
  } catch (e) {}
})();
</script>
"""
    js = js.replace("__DISABLE_COPY__", "true" if disable_copy else "false")
    js = js.replace("__DISABLE_TAB__", "true" if disable_tab else "false")
    js = js.replace("__QUIZ_ID__", str(quiz_id) if quiz_id is not None else "")
    components.html(js, height=0)


def _start_sidebar_clock(start_epoch, limit_seconds):
    """Run a live countdown clock in the sidebar timer element (updates every 0.5s)."""
    import streamlit.components.v1 as components

    js = """
<script>
(function() {
  var win = window.parent;
  var doc = win.document;
  if (win.__quizTimerInterval) { clearInterval(win.__quizTimerInterval); }
  var START = __START__;
  var LIMIT = __LIMIT__;
  function el() { return doc.getElementById('quiz-timer-clock'); }
  function fmt(total) {
    if (total < 0) { total = 0; }
    var m = Math.floor(total / 60);
    var s = total % 60;
    var mm = (m < 10 ? '0' : '') + m;
    var ss = (s < 10 ? '0' : '') + s;
    return mm + ':' + ss;
  }
  function tick() {
    var e = el();
    if (!e) { return; }
    var remaining = Math.max(0, Math.round(START + LIMIT - Date.now() / 1000));
    e.textContent = fmt(remaining);
    if (remaining <= 0) { e.style.color = '#ef4444'; }
  }
  win.__quizTimerInterval = setInterval(tick, 500);
  tick();
})();
</script>
"""
    js = js.replace("__START__", str(float(start_epoch)))
    js = js.replace("__LIMIT__", str(int(limit_seconds)))
    components.html(js, height=0)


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
        extras = ["🟢 enabled" if q.get("enabled", True) else "🔴 disabled"]
        if q.get("time_limit_minutes"):
            extras.append(f"⏱️ {q['time_limit_minutes']} min")
        if q.get("deadline"):
            extras.append(f"⏰ deadline {q['deadline']}")
        if q.get("tab_switch_disable"):
            extras.append("🔒 tab-switch disabled")
        if extras:
            st.caption(" · ".join(extras))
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

    # --- Timer & deadline ---
    cur_deadline = _parse_deadline(quiz.get("deadline"))
    edit_tl_col1, edit_tl_col2 = st.columns(2)
    with edit_tl_col1:
        new_time_limit = st.number_input(
            "Time limit in minutes (0 = no limit)",
            min_value=0,
            max_value=240,
            value=int(quiz.get("time_limit_minutes") or 0),
            step=1,
            key=f"edit_time_limit_{quiz['id']}",
        )
    with edit_tl_col2:
        has_deadline = st.checkbox(
            "Set a deadline",
            value=bool(cur_deadline),
            key=f"edit_has_deadline_{quiz['id']}",
        )
    new_deadline_str = None
    if has_deadline:
        d_col1, d_col2 = st.columns(2)
        with d_col1:
            d_date = st.date_input(
                "Deadline date",
                value=cur_deadline.date() if cur_deadline else datetime.now().date(),
                key=f"edit_deadline_date_{quiz['id']}",
            )
        with d_col2:
            d_time = st.time_input(
                "Deadline time",
                value=(
                    cur_deadline.time()
                    if cur_deadline
                    else datetime.now().time().replace(second=0, microsecond=0)
                ),
                key=f"edit_deadline_time_{quiz['id']}",
            )
        new_deadline_str = f"{d_date} {d_time.strftime('%H:%M')}"

    new_tab_switch_disable = st.checkbox(
        "Tabswitch Disable (stop students switching tabs)",
        value=bool(quiz.get("tab_switch_disable")),
        key=f"edit_tab_disable_{quiz['id']}",
    )
    enabled_key = f"edit_enabled_{quiz['id']}"

    def _apply_enabled():
        auth.update_quiz(
            quiz["id"], enabled=bool(st.session_state.get(enabled_key, True))
        )

    new_enabled = st.checkbox(
        "Quiz enabled for students",
        value=bool(quiz.get("enabled", True)),
        key=enabled_key,
        on_change=_apply_enabled,
    )
    st.caption("Changes to this checkbox are saved immediately.")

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
        auth.update_quiz(
            quiz["id"],
            title=new_title,
            level=new_level,
            data=data,
            time_limit_minutes=new_time_limit,
            deadline=new_deadline_str,
            tab_switch_disable=new_tab_switch_disable,
            enabled=new_enabled,
        )
        st.success("Quiz updated ✅")
        st.rerun()


# --- Question bank (upload your own questions) -------------------------------
def _student_section_questions(quiz, username, section, sdata):
    """Return the questions a student should see for a section.

    If the section is a question bank (has questions_per_student), pick a
    deterministic random subset for this student so everyone gets different
    questions at the same level.
    """
    qs = sdata.get("questions", [])
    per = sdata.get("questions_per_student")
    if isinstance(per, int) and 0 < per < len(qs):
        rng = random.Random(f"{quiz['id']}:{username}:{section}:pick")
        return rng.sample(qs, per)
    return qs


def _correct_to_index(value, options):
    """Convert a CSV 'correct' value (letter, 1-based number, or text) to index."""
    v = (value or "").strip()
    if not v:
        return None
    if v.lower() in ("a", "b", "c", "d"):
        return "abcd".index(v.lower())
    if v in options:
        return options.index(v)
    if v.isdigit():
        n = int(v)
        if 1 <= n <= len(options):
            return n - 1
        if 0 <= n < len(options):
            return n
    return None


def _parse_question_bank_csv(file_bytes, default_section=None, level=None):
    """Parse a CSV of questions into {section: [question dicts]}.

    Returns (sections_dict, valid_count, skipped_count).
    """
    import csv
    import io

    text = file_bytes.decode("utf-8-sig", errors="ignore")
    reader = csv.DictReader(io.StringIO(text))
    sections = {}
    valid = 0
    skipped = 0
    for row in reader:
        clean = {}
        for k, v in row.items():
            if k is None:
                continue
            clean[k.strip().lower()] = (v or "").strip()
        question = clean.get("question", "")
        options = [clean.get(f"option_{x}", "") for x in ("a", "b", "c", "d")]
        correct_idx = _correct_to_index(clean.get("correct", ""), options)
        row_level = clean.get("level", "").upper()
        if not question or any(not o for o in options) or correct_idx is None:
            skipped += 1
            continue
        if level and row_level and row_level != level:
            skipped += 1
            continue
        section_raw = clean.get("section") or default_section or "Vocabulary"
        matched = next(
            (s for s in SECTIONS if s.lower() == section_raw.strip().lower()),
            section_raw.strip(),
        )
        sections.setdefault(matched, []).append(
            {
                "question": question,
                "options": options,
                "correct_index": correct_idx,
                "explanation": clean.get("explanation", ""),
            }
        )
        valid += 1
    return sections, valid, skipped


def _bank_sections_from_questions(questions, default_section="Vocabulary"):
    """Group extracted question dicts into sections for a question bank."""
    sections = {}
    for q in questions:
        raw = str(q.get("section") or default_section).strip()
        matched = next(
            (s for s in SECTIONS if s.lower() == raw.lower()), default_section
        )
        item = {
            "question": q["question"],
            "options": q["options"],
            "correct_index": q["correct_index"],
            "explanation": q.get("explanation", ""),
        }
        sections.setdefault(matched, []).append(item)
    return sections


def _render_question_bank_preview(sections):
    """Render every uploaded bank question (with answers) for the instructor."""
    total = sum(len(v) for v in sections.values())
    with st.expander(f"Preview all uploaded questions ({total})", expanded=False):
        for section, qlist in sections.items():
            st.markdown(f"#### {section} — {len(qlist)} question(s)")
            for i, q in enumerate(qlist, start=1):
                st.markdown(f"**Q{i}. {q['question']}**")
                for j, option in enumerate(q["options"]):
                    marker = "✅" if j == q["correct_index"] else "⬜"
                    st.markdown(f"{marker} {option}")
                if q.get("explanation"):
                    st.caption(f"Explanation: {q['explanation']}")
                st.divider()


def _render_question_bank(user):
    """Instructor/admin UI to build a quiz from an uploaded question bank."""
    st.markdown(
        "Upload your own **question bank** as a CSV or a PDF. Each student gets a different "
        "random subset of the questions, all at the same level."
    )
    st.caption(
        "**CSV** columns: `question, option_a, option_b, option_c, option_d, correct, "
        "explanation, section, level` (`correct` = letter a-d, number 1-4, or the exact "
        "correct option text; `section`/`level` optional). "
        "**PDF**: the questions are extracted with AI, then shown below for you to check."
    )
    uploaded = st.file_uploader(
        "Question bank (CSV or PDF)", type=["csv", "pdf"], key="bank_file"
    )
    title = st.text_input("Quiz title", key="bank_title")

    c1, c2, c3 = st.columns(3)
    with c1:
        level = st.selectbox("Level", LEVELS, index=2, key="bank_level")
    with c2:
        per_student = st.number_input(
            "Questions per student",
            min_value=1,
            max_value=500,
            value=10,
            step=1,
            key="bank_per_student",
        )
    with c3:
        default_section = st.selectbox(
            "Section for rows without 'section'",
            SECTIONS,
            index=0,
            key="bank_default_section",
        )

    tl_col1, tl_col2 = st.columns(2)
    with tl_col1:
        time_limit_minutes = st.number_input(
            "Time limit in minutes (0 = no limit)",
            min_value=0,
            max_value=240,
            value=0,
            step=1,
            key="bank_time_limit",
        )
    with tl_col2:
        has_deadline = st.checkbox("Set a deadline", key="bank_has_deadline")
    deadline_str = None
    if has_deadline:
        d1, d2 = st.columns(2)
        with d1:
            d_date = st.date_input("Deadline date", key="bank_deadline_date")
        with d2:
            d_time = st.time_input("Deadline time", key="bank_deadline_time")
        deadline_str = f"{d_date} {d_time.strftime('%H:%M')}"
    tab_switch_disable = st.checkbox(
        "Tabswitch Disable (stop students switching tabs)", key="bank_tab_switch"
    )

    if uploaded is None:
        st.session_state.pop("bank_sections", None)
        st.session_state.pop("bank_file_key", None)
        return

    file_key = f"{uploaded.name}:{uploaded.size}:{level}:{default_section}"
    if st.session_state.get("bank_file_key") != file_key:
        st.session_state["bank_file_key"] = file_key
        st.session_state.pop("bank_sections", None)
        st.session_state.pop("bank_counts", None)

    is_pdf = uploaded.name.lower().endswith(".pdf")

    if is_pdf:
        from utils import extract_text_from_pdf

        with st.spinner("Reading the PDF..."):
            pdf_text, page_count = extract_text_from_pdf(uploaded.getvalue())
        if not pdf_text.strip():
            st.warning(
                "No text could be read from this PDF. It may be a scanned image instead of real text."
            )
            return
        st.info(f"PDF loaded — {page_count} page(s), {len(pdf_text):,} characters.")
        if st.button("Extract questions from PDF with AI ✨"):
            with st.spinner("Asking DeepSeek to extract the questions..."):
                try:
                    from quiz_generator import extract_questions_from_text

                    found = extract_questions_from_text(pdf_text, level=level)
                    bank = _bank_sections_from_questions(found, default_section)
                    st.session_state["bank_sections"] = bank
                    st.session_state["bank_counts"] = (len(found), 0)
                except Exception as exc:
                    st.error(f"Could not extract questions: {exc}")
    else:
        if "bank_sections" not in st.session_state:
            csv_sections, csv_valid, csv_skipped = _parse_question_bank_csv(
                uploaded.getvalue(), default_section=default_section, level=level
            )
            st.session_state["bank_sections"] = csv_sections
            st.session_state["bank_counts"] = (csv_valid, csv_skipped)

    sections = st.session_state.get("bank_sections")
    if not sections:
        if is_pdf:
            st.caption(
                "Click **Extract questions from PDF with AI** to turn the PDF into questions."
            )
        else:
            st.error("No usable questions found. Check the CSV columns and values.")
        return

    valid, skipped = st.session_state.get(
        "bank_counts", (sum(len(v) for v in sections.values()), 0)
    )
    summary = ", ".join(f"{k} ({len(v)})" for k, v in sections.items())
    st.success(
        f"Parsed **{valid}** question(s) — {summary}"
        + (f" · skipped {skipped} row(s)" if skipped else "")
    )
    small = [k for k, v in sections.items() if per_student > len(v)]
    if small:
        st.caption(
            "Questions per student is larger than the bank for: "
            + ", ".join(small)
            + " (students will get all questions in those sections)."
        )

    _render_question_bank_preview(sections)

    if st.button("Create quiz from bank", type="primary"):
        if not title.strip():
            st.warning("Please enter a quiz title.")
            return
        ordered = sorted(
            sections.items(),
            key=lambda kv: SECTIONS.index(kv[0]) if kv[0] in SECTIONS else 99,
        )
        sections_out = {}
        for section, qlist in ordered:
            sections_out[section] = {
                "passage": "",
                "questions": qlist,
                "questions_per_student": int(per_student),
            }
        data = {"sections": sections_out}
        quiz_id = auth.save_quiz(
            title,
            user["username"],
            level,
            data,
            time_limit_minutes=time_limit_minutes,
            deadline=deadline_str,
            tab_switch_disable=tab_switch_disable,
        )
        st.success(f"Created quiz **#{quiz_id} – {title}** with {valid} bank question(s).")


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
        # Only show the setup check to admins.
        if user["role"] == "admin":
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
    if level == "C1":
        st.caption("C1 Reading passages will be full-length essays or articles.")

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
    questions_per_student = st.number_input(
        "Questions per student (0 = all generated questions)",
        min_value=0,
        max_value=100,
        value=0,
        step=1,
        key="gen_questions_per_student",
    )
    title = st.text_input("Quiz title", value=uploaded.name.rsplit(".", 1)[0])

    tl_col1, tl_col2 = st.columns(2)
    with tl_col1:
        time_limit_minutes = st.number_input(
            "Time limit in minutes (0 = no limit)",
            min_value=0,
            max_value=240,
            value=0,
            step=1,
            key="gen_time_limit",
        )
    with tl_col2:
        has_deadline = st.checkbox("Set a deadline", key="gen_has_deadline")
    deadline_str = None
    if has_deadline:
        d_col1, d_col2 = st.columns(2)
        with d_col1:
            d_date = st.date_input("Deadline date", key="gen_deadline_date")
        with d_col2:
            d_time = st.time_input("Deadline time", key="gen_deadline_time")
        deadline_str = f"{d_date} {d_time.strftime('%H:%M')}"

    tab_switch_disable = st.checkbox(
        "Tabswitch Disable (stop students switching tabs)",
        key="gen_tab_switch_disable",
    )

    if st.button("Generate & save quiz ✨", type="primary"):
        if not selected_sections:
            st.warning("Pick at least one section.")
            return
        with st.spinner("Asking the AI to write your quiz..."):
            try:
                quiz = generate_quiz(text, level, selected_sections, questions_per_section)
                if questions_per_student and questions_per_student > 0:
                    for sec_data in quiz["sections"].values():
                        sec_data["questions_per_student"] = int(questions_per_student)
                quiz_id = auth.save_quiz(
                    title,
                    user["username"],
                    quiz["level"],
                    quiz,
                    time_limit_minutes=time_limit_minutes,
                    deadline=deadline_str,
                    tab_switch_disable=tab_switch_disable,
                )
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
            st.write(_format_reading_passage(data["passage"]))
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
    tab_instructor, tab_users, tab_generator, tab_bank, tab_edit = st.tabs(
        ["Create instructor", "Manage users", "Create quiz", "Question bank", "Edit quiz"]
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
            owned = auth.count_quizzes_owned_by(target)
            if owned:
                st.warning(
                    f"⚠️ Deleting '{target}' will also delete the **{owned}** quiz(zes) "
                    "they created and all student results for those quizzes."
                )
            if st.button("Delete account"):
                auth.delete_user(target)
                st.success(f"Deleted '{target}'.")
                st.rerun()

    with tab_generator:
        _render_generator(user)
        st.divider()
        _render_quiz_links()

    with tab_bank:
        _render_question_bank(user)

    with tab_edit:
        _render_quiz_editor(user, show_all=True)


# --- Instructor page ----------------------------------------------------------
def render_instructor_page(user):
    st.title("👩‍🏫 Instructor panel")
    tab_students, tab_quiz, tab_bank, tab_edit, tab_results = st.tabs(
        ["Student accounts", "Create quiz", "Question bank", "Edit quiz", "Results"]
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

    with tab_bank:
        _render_question_bank(user)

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

    # Students can only open a quiz through the link their instructor shared
    # (e.g. ...?quiz=3). There is no public list of quizzes to browse.
    requested = st.query_params.get("quiz")
    quiz = None
    if requested:
        try:
            quiz = auth.get_quiz(int(requested))
        except (TypeError, ValueError):
            quiz = None

    # Block access once the deadline has passed.
    deadline_dt = _parse_deadline(quiz.get("deadline")) if quiz else None
    if quiz is not None and deadline_dt and datetime.now() > deadline_dt:
        st.error(f"⏰ This quiz is closed. The deadline was **{quiz['deadline']}**.")
        quiz = None

    # Block access if the instructor has disabled the quiz.
    if quiz is not None and not quiz.get("enabled", True):
        st.error("🔴 This quiz is currently disabled by your instructor.")
        quiz = None

    if quiz is None:
        _set_quiz_guards(False, False)
        st.info(
            "Please open the quiz link your instructor shared with you. "
            "If you don't have a link, ask your instructor."
        )
    else:
        already = auth.list_attempts(quiz_id=quiz["id"], student=user["username"])
        if already:
            _set_quiz_guards(False, False)
            st.markdown(f"### {quiz['title']}")
            st.info("✅ You have already submitted this quiz. It is now closed for you.")
            st.dataframe(
                [
                    {
                        "quiz": a["quiz_title"],
                        "score": f"{a['score']}/{a['total']}",
                        "when": a["created_at"],
                    }
                    for a in already
                ],
                use_container_width=True,
            )
            return
        _set_quiz_guards(True, bool(quiz.get("tab_switch_disable")), quiz["id"])
        st.markdown(f"### {quiz['title']}")
        st.caption(f"Level: {quiz['level']}")
        if quiz.get("tab_switch_disable"):
            st.warning(
                "🔒 Tab switching is disabled for this quiz. Enter fullscreen before "
                "starting. Switching tabs or leaving fullscreen more than 2 times "
                "will auto-submit your quiz. Copying text is blocked."
            )
            st.button("Enter Fullscreen", key=f"fs_btn_{quiz['id']}")
        else:
            st.caption("🔒 Copying text is disabled for this quiz.")

        # --- Timer (starts the first time the student opens the quiz) ---
        time_limit = quiz.get("time_limit_minutes") or 0
        start_key = f"quiz_start_{quiz['id']}"
        if time_limit and start_key not in st.session_state:
            st.session_state[start_key] = datetime.now()
        if time_limit:
            start_time = st.session_state[start_key]
            remaining_seconds = max(
                0, int(time_limit * 60 - (datetime.now() - start_time).total_seconds())
            )
            mm, ss = divmod(remaining_seconds, 60)
            initial_clock = f"{mm:02d}:{ss:02d}"
            with st.sidebar:
                st.markdown("### ⏱️ Timer")
                st.markdown(
                    "<div style='font-size:26px;font-weight:700;letter-spacing:1px;'>"
                    f"<span id='quiz-timer-clock'>{initial_clock}</span></div>"
                    f"<div style='opacity:.7;'>Time limit: {time_limit} min</div>",
                    unsafe_allow_html=True,
                )
            _start_sidebar_clock(start_time.timestamp(), time_limit * 60)
        if quiz.get("deadline"):
            st.caption(f"⏰ Deadline: {quiz['deadline']}")

        from quiz_generator import grade_writing

        # Deterministic per-student shuffle so each student sees a different
        # order (and stays stable across reruns for the same student).
        rng_seed = f"{quiz['id']}:{user['username']}"
        display_numbers = {}

        data = quiz["data"]
        mcq_answers = {}
        writing_answers = {}

        with st.form(f"quiz_form_{quiz['id']}"):
            for section, sdata in data["sections"].items():
                st.markdown(f"#### {section}")
                if sdata.get("passage"):
                    st.info(_format_reading_passage(sdata["passage"]))
                qs = _student_section_questions(quiz, user["username"], section, sdata)
                order = list(range(len(qs)))
                random.Random(f"{rng_seed}:{section}").shuffle(order)
                for display_no, idx in enumerate(order, start=1):
                    q = qs[idx]
                    display_numbers[(section, idx)] = display_no
                    opt_order = list(range(len(q["options"])))
                    random.Random(f"{rng_seed}:{section}:{idx}").shuffle(opt_order)
                    shuffled_options = [q["options"][k] for k in opt_order]
                    st.markdown(f"**Q{display_no}. {q['question']}**")
                    mcq_answers[f"{section}:{idx}"] = st.radio(
                        "Choose one:",
                        shuffled_options,
                        index=None,
                        key=f"ans_{quiz['id']}_{section}_{idx}",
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
            fresh_quiz = auth.get_quiz(quiz["id"])
            if not fresh_quiz or not fresh_quiz.get("enabled", True):
                st.error(
                    "🔴 This quiz has been disabled by your instructor. "
                    "Your answers were not submitted."
                )
                return
            if time_limit:
                elapsed = (
                    datetime.now() - st.session_state[start_key]
                ).total_seconds()
                if elapsed > time_limit * 60:
                    st.error(
                        "⏱️ Time is up! Your answers were not submitted. "
                        "Ask your instructor if you need another attempt."
                    )
                    return

            # --- Multiple-choice grading ---
            mcq_total = 0
            mcq_score = 0
            mcq_feedback = []
            for section, sdata in data["sections"].items():
                qs = _student_section_questions(quiz, user["username"], section, sdata)
                for i, q in enumerate(qs):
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
            # Reset the timer so a retake starts fresh.
            if time_limit:
                st.session_state.pop(start_key, None)

            summary = f"Multiple-choice: **{mcq_score}/{mcq_total}**"
            if writing_results:
                wsum = sum(r["grade"]["score"] for r in writing_results)
                summary += f" · Writing: **{wsum}/{10 * len(writing_results)}**"
            st.success(summary)

            st.markdown("### Review your answers (correct answers revealed)")
            for section, i, q, chosen_text, is_correct in mcq_feedback:
                disp = display_numbers.get((section, i), i + 1)
                st.markdown(f"**{section} · Q{disp}. {q['question']}**")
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
    _set_quiz_guards(False, False)
    render_login()
    st.stop()

current_user = st.session_state["user"]
render_sidebar(current_user)

if current_user["role"] != "student":
    _set_quiz_guards(False, False)

if current_user["role"] == "admin":
    render_admin_page(current_user)
elif current_user["role"] == "instructor":
    render_instructor_page(current_user)
else:
    render_student_page(current_user)
