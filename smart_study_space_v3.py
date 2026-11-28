import os
import sqlite3
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

# Optional OpenAI integration. The app remains usable in offline/demo mode
# when the package or API key is not configured.
try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

APP_TITLE = "Study Space"
DB_PATH = "study_planner.db"

st.set_page_config(
    page_title="Study Space | Smart Learning Planner",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Nunito:wght@600;700;800&display=swap');
    html, body, [class*="css"] { font-family: 'DM Sans', sans-serif; }
    .stApp { background: linear-gradient(135deg, #fbfaff 0%, #f4f0ff 55%, #f8fbff 100%); }
    h1, h2, h3 { font-family: 'Nunito', sans-serif; color: #34245f; }
    .hero {
        background: linear-gradient(120deg, #6d55c7, #9a78df);
        padding: 1.35rem 1.6rem; border-radius: 20px; color: white;
        box-shadow: 0 8px 24px rgba(83, 58, 151, .16); margin-bottom: 1rem;
    }
    .hero h1 { color: white; margin: 0; font-size: 2.1rem; }
    .hero p { color: #f3efff; margin: .35rem 0 0 0; }
    div[data-testid="stMetric"] {
        background: white; padding: 15px 18px; border-radius: 16px;
        border: 1px solid #ebe5fb; box-shadow: 0 3px 12px rgba(60, 42, 105, .05);
    }
    div.stButton > button {
        border-radius: 12px; border: 0; font-weight: 700;
        background: #7459cb; color: white; padding: .55rem 1rem;
    }
    div.stButton > button:hover { background: #5e43b5; color: white; }
    .soft-card {
        background: white; border: 1px solid #e9e2fb; border-radius: 16px;
        padding: 1rem 1.1rem; margin-bottom: .7rem;
    }
    .small-note { color: #6f6880; font-size: .9rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                exam_date TEXT,
                daily_hours REAL DEFAULT 1
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chapters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                estimated_hours REAL DEFAULT 2,
                completed INTEGER DEFAULT 0,
                FOREIGN KEY(subject_id) REFERENCES subjects(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chapter_id INTEGER NOT NULL,
                study_date TEXT NOT NULL,
                hours REAL NOT NULL,
                completed INTEGER DEFAULT 0,
                FOREIGN KEY(chapter_id) REFERENCES chapters(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS question_sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                chapter TEXT NOT NULL,
                created_at TEXT NOT NULL,
                content TEXT NOT NULL
            )
        """)


def read_df(query, params=()):
    with db() as conn:
        return pd.read_sql_query(query, conn, params=params)


def add_demo_data():
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        if count:
            return False
        samples = [
            ("Physics", (date.today() + timedelta(days=18)).isoformat(), 2.0,
             ["Electric Charges and Fields", "Electrostatic Potential and Capacitance", "Current Electricity"]),
            ("Chemistry", (date.today() + timedelta(days=25)).isoformat(), 1.5,
             ["Solutions", "Electrochemistry", "Chemical Kinetics"]),
            ("Mathematics", (date.today() + timedelta(days=30)).isoformat(), 2.0,
             ["Relations and Functions", "Matrices", "Determinants"]),
        ]
        for subject, exam, hours, chapters in samples:
            cur = conn.execute(
                "INSERT INTO subjects(name, exam_date, daily_hours) VALUES(?,?,?)",
                (subject, exam, hours),
            )
            sid = cur.lastrowid
            for chapter in chapters:
                conn.execute(
                    "INSERT INTO chapters(subject_id, name, estimated_hours) VALUES(?,?,?)",
                    (sid, chapter, 2.0),
                )
    return True


def get_subjects():
    return read_df("SELECT * FROM subjects ORDER BY name")


def get_chapters(subject_id=None):
    if subject_id is None:
        return read_df("""
            SELECT c.*, s.name AS subject_name FROM chapters c
            JOIN subjects s ON s.id=c.subject_id ORDER BY s.name, c.id
        """)
    return read_df("SELECT * FROM chapters WHERE subject_id=? ORDER BY id", (int(subject_id),))


def generate_timetable(days=7):
    subjects = get_subjects()
    chapters = get_chapters()
    if subjects.empty or chapters.empty:
        return 0
    start = date.today()
    created = 0
    with db() as conn:
        # Keep completed tasks and replace only future unfinished tasks.
        conn.execute(
            "DELETE FROM tasks WHERE completed=0 AND study_date>=?",
            (start.isoformat(),),
        )
        remaining = []
        for _, row in chapters.iterrows():
            if int(row["completed"]) == 0:
                remaining.append({
                    "chapter_id": int(row["id"]),
                    "subject_id": int(row["subject_id"]),
                    "hours": float(row["estimated_hours"]),
                    "exam": next((s["exam_date"] for _, s in subjects.iterrows()
                                  if int(s["id"]) == int(row["subject_id"]) and s["exam_date"]), None),
                })
        remaining.sort(key=lambda x: x["exam"] or "9999-12-31")
        for offset in range(days):
            study_day = start + timedelta(days=offset)
            daily_budget = 0.0
            for _, subject in subjects.iterrows():
                daily_budget += float(subject["daily_hours"] or 0)
            if daily_budget <= 0:
                daily_budget = 2.0
            while daily_budget > 0.01 and remaining:
                item = remaining[0]
                slot = min(1.0, item["hours"], daily_budget)
                if slot <= 0:
                    remaining.pop(0)
                    continue
                conn.execute(
                    "INSERT INTO tasks(chapter_id, study_date, hours, completed) VALUES(?,?,?,0)",
                    (item["chapter_id"], study_day.isoformat(), slot),
                )
                item["hours"] -= slot
                daily_budget -= slot
                created += 1
                if item["hours"] <= 0.01:
                    remaining.pop(0)
    return created


def get_ai_client():
    if OpenAI is None:
        return None, "The OpenAI package is not installed. Install it with: pip install openai"
    api_key = os.getenv("OPENAI_API_KEY")
    try:
        if not api_key and "OPENAI_API_KEY" in st.secrets:
            api_key = st.secrets["OPENAI_API_KEY"]
    except Exception:
        pass
    if not api_key:
        return None, "AI is not connected yet. A parent or teacher can configure an API key securely."
    try:
        return OpenAI(api_key=api_key), None
    except Exception as exc:
        return None, f"Could not start the AI connection: {exc}"


def generate_questions(subject, chapter, class_level, board, question_types, count, extra_notes):
    client, error = get_ai_client()
    if client is None:
        return None, error
    model = os.getenv("OPENAI_MODEL", "gpt-5.5")
    prompt = f"""
You are a careful school learning assistant. Create a useful practice question set.
Student level: {class_level}
Board/curriculum: {board}
Subject: {subject}
Chapter: {chapter}
Question types requested: {", ".join(question_types)}
Approximate number of questions: {count}
Extra syllabus context: {extra_notes or "Not provided"}

Requirements:
- Give clear, exam-style practice questions appropriate to this level.
- Organise by question type and include mark values where sensible.
- Include a concise answer key / key points after the questions.
- For numerical problems, show the needed data and a clear step-by-step solution.
- Do not claim these are guaranteed, leaked, or predicted exam questions.
- If chapter or syllabus details are uncertain, say so and avoid inventing textbook-specific claims.
- Keep the language student-friendly and accurate.
Use headings and numbered lists. Do not add a study timetable.
"""
    try:
        response = client.responses.create(model=model, input=prompt)
        return response.output_text, None
    except Exception as exc:
        return None, (
            "The AI request could not be completed. Check the API key, internet connection, "
            f"and configured model ({model}). Details: {exc}"
        )


init_db()

with st.sidebar:
    st.markdown("## 📚 Study Space")
    st.caption("Plan • Practise • Progress")
    page = st.radio(
        "Navigate",
        ["Dashboard", "My Subjects", "Smart Timetable", "Question Studio", "Progress"],
        label_visibility="collapsed",
    )
    st.divider()
    if st.button("✨ Load demo data", use_container_width=True):
        added = add_demo_data()
        st.success("Demo data added!" if added else "Your subjects already exist.")
        st.rerun()
    st.markdown(
        '<p class="small-note">Version 3.0 · AI question support</p>',
        unsafe_allow_html=True,
    )

if page == "Dashboard":
    st.markdown(
        '<div class="hero"><h1>Welcome to Study Space ✨</h1>'
        '<p>Your study journey, organised in one calm space.</p></div>',
        unsafe_allow_html=True,
    )
    subjects = get_subjects()
    chapters = get_chapters()
    tasks = read_df("""
        SELECT t.*, c.name AS chapter_name, s.name AS subject_name
        FROM tasks t JOIN chapters c ON c.id=t.chapter_id
        JOIN subjects s ON s.id=c.subject_id ORDER BY t.study_date, t.id
    """)
    total_chapters = len(chapters)
    completed_chapters = int(chapters["completed"].sum()) if not chapters.empty else 0
    completed_tasks = int(tasks["completed"].sum()) if not tasks.empty else 0
    total_tasks = len(tasks)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Subjects", len(subjects))
    c2.metric("Chapters", total_chapters)
    c3.metric("Chapters completed", f"{completed_chapters}/{total_chapters}")
    c4.metric("Study tasks done", f"{completed_tasks}/{total_tasks}")
    st.subheader("Your next steps")
    st.markdown(
        """
        <div class="soft-card">📝 <b>1. Add your subjects and chapters</b><br>
        <span class="small-note">Enter your exam dates and the time you can study each day.</span></div>
        <div class="soft-card">🗓️ <b>2. Build your timetable</b><br>
        <span class="small-note">Create a practical plan and tick off each completed session.</span></div>
        <div class="soft-card">💡 <b>3. Practise in Question Studio</b><br>
        <span class="small-note">Generate chapter-wise questions and an answer key with AI.</span></div>
        """,
        unsafe_allow_html=True,
    )
    if not subjects.empty:
        st.subheader("Upcoming exams")
        view = subjects.copy()
        view["exam_date"] = pd.to_datetime(view["exam_date"], errors="coerce").dt.date
        view["Days left"] = view["exam_date"].apply(
            lambda d: (d - date.today()).days if pd.notna(d) else "Not set"
        )
        st.dataframe(view[["name", "exam_date", "Days left"]].rename(
            columns={"name": "Subject", "exam_date": "Exam date"}
        ), use_container_width=True, hide_index=True)

elif page == "My Subjects":
    st.title("📖 My Subjects")
    with st.form("add_subject_form", clear_on_submit=True):
        st.subheader("Add a subject")
        name = st.text_input("Subject name")
        exam_date = st.date_input("Exam date", value=date.today() + timedelta(days=30))
        daily_hours = st.number_input("Daily study time (hours)", min_value=0.5, max_value=12.0, value=1.5, step=0.5)
        submitted = st.form_submit_button("Add subject")
        if submitted:
            if not name.strip():
                st.error("Please enter a subject name.")
            else:
                with db() as conn:
                    conn.execute(
                        "INSERT INTO subjects(name, exam_date, daily_hours) VALUES(?,?,?)",
                        (name.strip(), exam_date.isoformat(), float(daily_hours)),
                    )
                st.success("Subject added!")
                st.rerun()

    subjects = get_subjects()
    if not subjects.empty:
        st.subheader("Add chapters")
        options = {f"{r['name']} (exam: {r['exam_date'] or 'not set'})": int(r["id"])
                   for _, r in subjects.iterrows()}
        chosen = st.selectbox("Choose a subject", list(options.keys()))
        with st.form("add_chapter_form", clear_on_submit=True):
            chapter_name = st.text_input("Chapter name")
            estimated = st.number_input("Estimated study hours", min_value=0.5, max_value=30.0, value=2.0, step=0.5)
            add_ch = st.form_submit_button("Add chapter")
            if add_ch:
                if not chapter_name.strip():
                    st.error("Please enter a chapter name.")
                else:
                    with db() as conn:
                        conn.execute(
                            "INSERT INTO chapters(subject_id, name, estimated_hours) VALUES(?,?,?)",
                            (options[chosen], chapter_name.strip(), float(estimated)),
                        )
                    st.success("Chapter added!")
                    st.rerun()
        st.subheader("Your chapter list")
        ch = get_chapters()
        if not ch.empty:
            st.dataframe(ch[["subject_name", "name", "estimated_hours", "completed"]].rename(
                columns={"subject_name": "Subject", "name": "Chapter",
                         "estimated_hours": "Estimated hours", "completed": "Completed"}
            ), use_container_width=True, hide_index=True)
            chapter_to_complete = st.selectbox(
                "Mark a chapter complete",
                options=ch["id"].tolist(),
                format_func=lambda cid: f"{ch.loc[ch.id == cid, 'subject_name'].iloc[0]} — {ch.loc[ch.id == cid, 'name'].iloc[0]}",
            )
            if st.button("Mark selected chapter complete"):
                with db() as conn:
                    conn.execute("UPDATE chapters SET completed=1 WHERE id=?", (int(chapter_to_complete),))
                st.success("Chapter marked complete.")
                st.rerun()
    else:
        st.info("Add your first subject to get started.")

elif page == "Smart Timetable":
    st.title("🗓️ Smart Timetable")
    st.write("Build a simple study plan using your exam dates, chapter estimates, and daily study hours.")
    days = st.slider("Plan length (days)", min_value=3, max_value=14, value=7)
    if st.button("⚡ Generate my timetable"):
        count = generate_timetable(days)
        st.success(f"Created {count} study sessions.")
        st.rerun()
    tasks = read_df("""
        SELECT t.id, t.study_date, t.hours, t.completed, c.name AS chapter,
               s.name AS subject
        FROM tasks t JOIN chapters c ON c.id=t.chapter_id
        JOIN subjects s ON s.id=c.subject_id
        ORDER BY t.study_date, t.id
    """)
    if not tasks.empty:
        tasks["study_date"] = pd.to_datetime(tasks["study_date"]).dt.date
        st.dataframe(tasks[["study_date", "subject", "chapter", "hours", "completed"]].rename(
            columns={"study_date": "Date", "subject": "Subject", "chapter": "Chapter",
                     "hours": "Hours", "completed": "Completed"}
        ), use_container_width=True, hide_index=True)
        pending = tasks[tasks["completed"] == 0]
        if not pending.empty:
            task_id = st.selectbox(
                "Choose a session to mark complete",
                pending["id"].tolist(),
                format_func=lambda tid: (
                    f"{pending.loc[pending.id == tid, 'study_date'].iloc[0]} — "
                    f"{pending.loc[pending.id == tid, 'subject'].iloc[0]}: "
                    f"{pending.loc[pending.id == tid, 'chapter'].iloc[0]}"
                ),
            )
            if st.button("✅ Mark session complete"):
                with db() as conn:
                    conn.execute("UPDATE tasks SET completed=1 WHERE id=?", (int(task_id),))
                st.success("Nice work — session completed!")
                st.rerun()
    else:
        st.info("No timetable yet. Add subjects and chapters, then generate your plan.")

elif page == "Question Studio":
    st.markdown(
        '<div class="hero"><h1>💡 Question Studio</h1>'
        '<p>Choose a chapter and create a focused practice set.</p></div>',
        unsafe_allow_html=True,
    )
    st.info(
        "AI creates practice questions and answer guidance for revision. "
        "These are not guaranteed exam questions; check them against your textbook and teacher's syllabus."
    )
    subjects = get_subjects()
    chapters = get_chapters()
    if subjects.empty or chapters.empty:
        st.warning("Add a subject and at least one chapter in My Subjects first.")
    else:
        subject_names = sorted(chapters["subject_name"].unique().tolist())
        subject_name = st.selectbox("Subject", subject_names)
        subject_chapters = chapters[chapters["subject_name"] == subject_name]
        chapter_name = st.selectbox("Select chapter", subject_chapters["name"].tolist())
        col1, col2 = st.columns(2)
        with col1:
            class_level = st.selectbox("Class / level", ["Class 12", "Class 11", "Class 10", "Other"])
            board = st.selectbox("Board / curriculum", ["CBSE", "State Board", "ICSE", "Other"])
        with col2:
            count = st.slider("Approximate number of questions", 5, 25, 12)
            question_types = st.multiselect(
                "Question types",
                ["MCQs", "1-mark", "2-mark", "3-mark", "5-mark", "Numericals / problems", "Case-based questions"],
                default=["MCQs", "2-mark", "3-mark", "5-mark"],
            )
        extra_notes = st.text_area(
            "Optional syllabus details (topics included / excluded)",
            placeholder="Example: Include applications and derivations; skip deleted portions.",
        )
        if st.button("✨ Generate chapter questions", disabled=not question_types):
            with st.spinner("Preparing your chapter-wise practice questions..."):
                result, error = generate_questions(
                    subject_name, chapter_name, class_level, board,
                    question_types, count, extra_notes
                )
            if error:
                st.error(error)
                st.markdown(
                    "**To enable in-app AI:** install `openai`, then have a parent or teacher "
                    "configure `OPENAI_API_KEY` as an environment variable or Streamlit secret. "
                    "Never paste the API key into this chat or directly into the Python file."
                )
                with st.expander("See a sample question-set layout"):
                    st.markdown(
                        f"### {subject_name} — {chapter_name}\n"
                        "1. **MCQ:** Which statement best describes the central idea of this chapter?\n"
                        "2. **Short answer:** State and explain one important definition from the chapter.\n"
                        "3. **Application:** Solve a textbook-style problem based on a key concept.\n\n"
                        "**Answer key:** Use your prescribed textbook to verify the exact definitions, "
                        "formulae, and worked steps for your syllabus."
                    )
            else:
                st.session_state["latest_question_set"] = result
                st.session_state["latest_question_subject"] = subject_name
                st.session_state["latest_question_chapter"] = chapter_name
                with db() as conn:
                    conn.execute(
                        "INSERT INTO question_sets(subject, chapter, created_at, content) VALUES(?,?,?,?)",
                        (subject_name, chapter_name, datetime.now().isoformat(timespec="seconds"), result),
                    )
        if "latest_question_set" in st.session_state:
            st.divider()
            st.subheader(
                f"Practice set: {st.session_state.get('latest_question_subject', '')} — "
                f"{st.session_state.get('latest_question_chapter', '')}"
            )
            st.markdown(st.session_state["latest_question_set"])
            st.download_button(
                "⬇️ Download question set",
                data=st.session_state["latest_question_set"],
                file_name="study_space_question_set.md",
                mime="text/markdown",
            )
    st.caption("AI answers should be checked against your prescribed textbook, class notes, and teacher's instructions.")

elif page == "Progress":
    st.title("📈 My Progress")
    chapters = get_chapters()
    tasks = read_df("SELECT * FROM tasks")
    if chapters.empty:
        st.info("Add subjects and chapters to see your progress.")
    else:
        done = int(chapters["completed"].sum())
        total = len(chapters)
        progress = done / total if total else 0
        st.metric("Chapter completion", f"{done} of {total}")
        st.progress(progress)
        st.write(f"**{progress * 100:.0f}%** of your chapters are marked complete.")
        if not tasks.empty:
            task_done = int(tasks["completed"].sum())
            st.metric("Study sessions completed", f"{task_done} of {len(tasks)}")
            by_subject = read_df("""
                SELECT s.name AS subject, COUNT(t.id) AS sessions,
                       SUM(t.completed) AS completed
                FROM tasks t JOIN chapters c ON c.id=t.chapter_id
                JOIN subjects s ON s.id=c.subject_id
                GROUP BY s.name
            """)
            if not by_subject.empty:
                st.subheader("Sessions by subject")
                st.bar_chart(by_subject.set_index("subject")[["sessions", "completed"]])
        else:
            st.caption("Generate a timetable to track completed study sessions.")

st.divider()
st.caption("Study Space 3.0 · A student-friendly planner with AI-assisted practice questions.")
