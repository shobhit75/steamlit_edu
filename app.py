"""EduSphere on Streamlit. No login: choose a demo person in the sidebar."""
import re

import streamlit as st

from core import services as svc
from core.db import init_db, query

st.set_page_config(page_title="EduSphere", page_icon="🎓", layout="wide")


@st.cache_resource
def _setup():
    init_db()


_setup()
state = st.session_state


def md(value) -> str:
    """Escape user-entered text before Streamlit renders it as Markdown."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~$:])", r"\\\1", str(value or ""))


def act(action, *args, ok=None, **kwargs):
    """Run a business action; on success remember the message and rerun."""
    try:
        result = action(*args, **kwargs)
    except svc.DomainError as error:
        st.error(str(error))
        return None
    if ok:
        state.flash = ok
    return True if result is None else result


def flash():
    if message := state.pop("flash", None):
        st.success(message)


# ---------- public ----------
# (title, page, demo person who can use it, detail)
JOURNEY = [
    ("Create and publish a course", "studio", 2, "As the instructor, create a course, add lessons, and publish."),
    ("Discover and enroll", "catalog", None, "Browse published courses and enroll."),
    ("Learn and record progress", "learning", 1, "Open an enrolled course and its course room."),
    ("Attempt and submit work", "learning", 1, "Choose an enrolled course, then start a published assessment."),
    ("Grade and give feedback", "grading", 3, "As an assigned assessor, pick a submission from the review queue."),
    ("Verify certificate eligibility", "learning", 1, "Check completion requirements and issue a certificate when eligible."),
]
MODULES = [
    ("Course studio", "Build courses from topics, lessons, prerequisites, and versioned assessments.",
     "Instructors and authors", "Available"),
    ("Learning space", "Discover courses, enroll, study lessons, and keep a reliable progress record.",
     "Learners", "Available"),
    ("Assessment desk", "Take quizzes, submit assignments, review feedback, and track results.",
     "Learners and assessors", "Available"),
    ("Learning insights", "Understand completion, cohort performance, and transparent at-risk signals.",
     "Instructors and administrators", "In progress"),
]
NEEDS = {"studio": {"instructor", "course_author", "administrator"}, "learning": {"learner"},
         "grading": {"assessor", "administrator"}}


def home():
    st.caption("A learning platform that follows the whole journey")
    st.title("Make every step of learning *count.*")
    st.write("Move from course creation to enrollment, learning, assessment, feedback, and certificate "
             "verification through connected, saved workflows.")
    st.header("From course creation to achievement.")
    st.write("Choose a step. If your current person cannot do it, the matching demo person is selected for you.")
    for row in (JOURNEY[:3], JOURNEY[3:]):
        for column, step in zip(st.columns(3), row):
            title, page, person, detail = step
            number = JOURNEY.index(step) + 1
            with column.container(border=True):
                st.caption(f"{number:02d}")
                st.markdown(f"**{title}**")
                st.write(detail)
                if st.button("Open workflow ↗", key=f"step-{number}"):
                    if person and not svc.roles(state.user_id) & NEEDS[page]:
                        state.pick_user = person
                    state.goto = page
                    st.rerun()
    st.header("Purpose-built spaces for every role.")
    for column, (title, description, audience, status) in zip(st.columns(4), MODULES):
        with column.container(border=True):
            st.markdown(f"**{title}**")
            st.write(description)
            st.caption(f"{audience} · {status}")


def catalog():
    st.title("Course catalog")
    flash()
    learner = "learner" in svc.roles(state.user_id)
    mine = {e["course_version_id"] for e in svc.enrollments(state.user_id)}
    for course in svc.catalog():
        with st.container(border=True):
            st.subheader(md(course["title"]))
            st.caption(md(f"{course['instructor']} · Version {course['version_number']}"))
            st.write(md(course["description"]))
            with st.expander("Course outline"):
                for topic in svc.outline(course["version_id"]):
                    st.markdown(f"**{md(topic['title'])}**")
                    for lesson in topic["lessons"]:
                        st.write(md(lesson["title"]))
            if course["version_id"] in mine:
                st.caption("✓ Enrolled")
            elif learner:
                if st.button("Enroll", key=f"enroll-{course['course_id']}", type="primary"):
                    if act(svc.enroll, state.user_id, course["course_id"], ok="Enrolled. Open My learning."):
                        st.rerun()


def verify():
    st.title("Certificate verification")
    number = st.text_input("Certificate number", st.query_params.get("cert", ""), max_chars=80)
    if not number:
        return
    c = svc.verify_certificate(number)
    if not c:
        st.error("No certificate matches this number.")
        return
    if c["revoked_at"]:
        st.error(f"Revoked certificate (revoked {c['revoked_at'][:10]}).")
    else:
        st.success("Valid certificate")
    st.header(md(c["course_title"]))
    st.subheader(md(c["learner_name"]))
    st.write(md(f"{c['certificate_number']} · Course version {c['course_version']} · Issued {c['issued_at'][:10]}"))


# ---------- learner ----------
def my_learning():
    st.title("My learning")
    flash()
    mine = {e["id"]: e for e in svc.enrollments(state.user_id)}
    if not mine:
        st.info("No courses yet. Enroll from the course catalog.")
        return
    eid = st.selectbox("Course", list(mine), format_func=lambda i: mine[i]["title"], key=f"course-{state.user_id}")
    if state.get("attempt_id"):
        attempt = svc.get_attempt(state.user_id, state.attempt_id)
        if attempt and attempt["enrollment_id"] == eid:
            return attempt_view(attempt)
    course = mine[eid]
    status = svc.completion(state.user_id, eid)
    done, total = status["lessons"]
    st.progress(done / total if total else 0.0, text=f"{done} of {total} lessons completed")
    passed, required = status["assessments"]
    st.caption(f"Required assessments passed: {passed} / {required}")
    certificate = status["certificate"]
    if certificate and certificate["revoked_at"]:
        st.error(f"Certificate {certificate['certificate_number']} was revoked: a completion requirement is no longer met.")
    elif certificate:
        st.success(f"Certificate issued: {certificate['certificate_number']} (check it on Verify certificate)")
    elif status["eligible"]:
        if st.button("Issue my course certificate", type="primary"):
            if act(svc.issue_certificate, state.user_id, eid, ok="Certificate issued."):
                st.rerun()

    lessons_tab, tests_tab = st.tabs(["Lessons", "Assessments"])
    with lessons_tab:
        states = svc.lesson_states(eid)
        lessons = {l["id"]: l for t in svc.outline(course["course_version_id"]) for l in t["lessons"]}
        lid = st.radio("Lesson", list(lessons), key=f"lesson-{eid}", format_func=lambda i: md(
            ("✓ " if states.get(i) == "completed" else "") + lessons[i]["title"]))
        lesson = lessons[lid]
        if svc.is_locked(eid, lid):
            st.warning("Complete the required earlier lesson before opening this lesson.")
        else:
            st.subheader(md(lesson["title"]))
            if lesson["summary"]:
                st.caption(md(lesson["summary"]))
            if lesson["content_type"] == "text":
                st.text(lesson["body"])
            else:
                st.link_button("Open lesson resource", lesson["content_url"])
            if states.get(lid) != "completed":
                a, b = st.columns(2)
                if a.button("Save as in progress"):
                    if act(svc.set_progress, state.user_id, eid, lid, "in_progress", ok="Progress saved."):
                        st.rerun()
                if b.button("Mark lesson complete", type="primary"):
                    if act(svc.set_progress, state.user_id, eid, lid, "completed", ok="Lesson completed."):
                        st.rerun()
    with tests_tab:
        tests = [a for a in svc.course_assessments(course["course_version_id"]) if a["published"]]
        if not tests:
            st.info("This course has no assessments.")
        for a in tests:
            assessment_card(eid, a)


def assessment_card(eid, a):
    v = a["published"]
    history = svc.attempts(eid, a["id"])
    used = sum(t["assessment_version_id"] == v["id"] for t in history)
    with st.container(border=True):
        st.subheader(md(a["title"]))
        st.caption(f"{a['kind'].title()} · V{v['version_number']} · {used} / {v['attempt_limit']} attempts used · "
                   f"pass mark {v['pass_mark']:g}%" + (" · required" if v["required_for_completion"] else ""))
        st.write(md(a["instructions"]))
        last = history[0] if history else None
        if last and last["status"] == "in_progress":
            if st.button("Resume attempt", key=f"resume-{a['id']}"):
                state.attempt_id = last["id"]
                st.rerun()
            return
        if last and last["status"] == "submitted":
            st.info("Awaiting grading")
        elif last and last["status"] == "graded":
            st.write(f"Latest: {last['score']:g} / {last['max_score']:g} · {'Passed' if last['passed'] else 'Not passed'}")
            if g := svc.latest_grade(last["id"]):
                for s in g["scores"]:
                    st.write(md(f"{s['name']}: {s['awarded_points']:g} / {s['max_points']:g} {s['assessor_comment'] or ''}"))
                if g["feedback"]:
                    st.info(md(g["feedback"]))
        elif last:
            st.warning("The last attempt ran out of time.")
        if used < v["attempt_limit"]:
            if st.button("Start assessment", key=f"start-{a['id']}", type="primary"):
                if attempt_id := act(svc.start_attempt, state.user_id, eid, v["id"]):
                    state.attempt_id = attempt_id
                    st.rerun()


def attempt_view(t):
    if st.button("← Back to course"):
        del state.attempt_id
        st.rerun()
    st.header(md(t["title"]))
    st.write(md(t["instructions"]))
    if t["status"] != "in_progress":
        if t["status"] == "graded":
            (st.success if t["passed"] else st.error)(
                f"Score {t['score']:g} / {t['max_score']:g} · {'Passed' if t['passed'] else 'Not passed'}")
        else:
            st.info("Submitted. Awaiting grading." if t["status"] == "submitted" else "Time ran out for this attempt.")
        return
    if t["expires_at"]:
        st.warning(f"Submit before {t['expires_at']} UTC. Late answers are not accepted.")
    questions, rubric = svc.content(t["assessment_version_id"])
    with st.form(f"attempt-{t['id']}"):
        answers, body = {}, None
        for n, q in enumerate(questions, 1):
            st.markdown(f"**{n}. {md(q['prompt'])}** ({q['points']:g} points)")
            labels = {o["id"]: md(o["option_text"]) for o in q["options"]}
            if q["question_type"] == "single_choice":
                pick = st.radio("Answer", list(labels), format_func=labels.get, index=None,
                                key=f"t{t['id']}q{q['id']}", label_visibility="collapsed")
                answers[q["id"]] = [pick] if pick else []
            else:
                answers[q["id"]] = [i for i, label in labels.items() if st.checkbox(label, key=f"t{t['id']}o{i}")]
        if t["kind"] == "assignment":
            for c in rubric:
                st.write(md(f"{c['name']} ({c['max_points']:g} points) {c['description'] or ''}"))
            body = st.text_area("Your response", max_chars=100_000, height=240)
        if st.form_submit_button("Submit", type="primary"):
            if act(svc.submit_attempt, state.user_id, t["id"], answers, body):
                st.rerun()


# ---------- instructor ----------
def studio():
    st.title("Course studio")
    flash()
    with st.expander("Create a course"):
        with st.form("new-course", clear_on_submit=True):
            title = st.text_input("Course title", max_chars=220)
            description = st.text_area("Description", max_chars=10_000)
            if st.form_submit_button("Create draft", type="primary"):
                if act(svc.create_course, state.user_id, title, description, ok="Draft created."):
                    st.rerun()
    mine = {c["id"]: c for c in svc.managed_courses(state.user_id)}
    if not mine:
        return
    cid = st.selectbox("Course", list(mine), format_func=lambda i: f"{mine[i]['title']} ({mine[i]['status']})")
    version = svc.latest_version(cid)
    topics = svc.outline(version["id"])
    for topic in topics:
        st.markdown(f"**{topic['position']}. {md(topic['title'])}**")
        for lesson in topic["lessons"]:
            st.write(md(f"{lesson['title']} ({lesson['content_type']})"))
    if version["status"] != "draft":
        st.info("Published. Content is fixed; add assessments on the Assessments page.")
        return
    with st.form("topic", clear_on_submit=True):
        st.subheader("Add a topic")
        title = st.text_input("Topic title", max_chars=220)
        description = st.text_input("Topic description")
        if st.form_submit_button("Add topic"):
            if act(svc.add_topic, state.user_id, cid, title, description, ok="Topic added."):
                st.rerun()
    if topics:
        names = {t["id"]: t["title"] for t in topics}
        with st.form("lesson", clear_on_submit=True):
            st.subheader("Add a lesson")
            topic_id = st.selectbox("Topic", list(names), format_func=names.get)
            title = st.text_input("Lesson title", max_chars=220)
            summary = st.text_input("Summary")
            kind = st.selectbox("Content type", ["text", "video", "file", "external"])
            body = st.text_area("Lesson text (for text lessons)")
            url = st.text_input("Content URL (for other types)")
            minutes = st.number_input("Estimated minutes (0 = not set)", 0, 1440, 0)
            if st.form_submit_button("Add lesson"):
                if act(svc.add_lesson, state.user_id, cid, topic_id, title, summary, kind, body, url, int(minutes),
                       ok="Lesson added."):
                    st.rerun()
    if st.button("Publish course", type="primary"):
        if act(svc.publish_course, state.user_id, cid, ok="Course published."):
            st.rerun()


def content_editor(kind, prefix, questions=(), rubric=()):
    """Inputs for quiz questions or rubric criteria. Returns (questions, rubric)."""
    existing = questions if kind == "quiz" else rubric
    label = "Number of questions" if kind == "quiz" else "Number of rubric criteria"
    count = st.number_input(label, 1, 100 if kind == "quiz" else 30, max(1, len(existing)), key=f"{prefix}-n")
    out = []
    for i in range(int(count)):
        old = existing[i] if i < len(existing) else None
        with st.container(border=True):
            if kind == "quiz":
                prompt = st.text_input(f"Question {i + 1}", old["prompt"] if old else "", key=f"{prefix}-p{i}")
                a, b = st.columns(2)
                types = ["single_choice", "multiple_choice"]
                qtype = a.selectbox("Type", types, types.index(old["question_type"]) if old else 0, key=f"{prefix}-t{i}")
                points = b.number_input("Points", 0.5, 100_000.0, float(old["points"]) if old else 1.0, key=f"{prefix}-s{i}")
                default = "\n".join(("*" if o["is_correct"] else "") + o["option_text"] for o in old["options"]) if old else ""
                raw = st.text_area("Options, one per line. Start correct ones with *", default, key=f"{prefix}-o{i}")
                options = [(line.strip().lstrip("*").strip(), line.strip().startswith("*"))
                           for line in raw.splitlines() if line.strip()]
                out.append({"prompt": prompt, "type": qtype, "points": points, "options": options})
            else:
                name = st.text_input(f"Criterion {i + 1}", old["name"] if old else "", key=f"{prefix}-c{i}")
                guide = st.text_input("Grading guidance", (old["description"] or "") if old else "", key=f"{prefix}-g{i}")
                points = st.number_input("Maximum points", 0.5, 100_000.0, float(old["max_points"]) if old else 10.0,
                                         key=f"{prefix}-m{i}")
                out.append({"name": name, "description": guide or None, "max_points": points})
    return (out, []) if kind == "quiz" else ([], out)


def rules_editor(prefix, v=None):
    a, b, c = st.columns(3)
    limit = a.number_input("Allowed attempts", 1, 20, v["attempt_limit"] if v else 1, key=f"{prefix}-l")
    mark = b.number_input("Pass mark (%)", 0.0, 100.0, float(v["pass_mark"]) if v else 60.0, key=f"{prefix}-k")
    minutes = c.number_input("Time limit in minutes (0 = none)", 0, 600, (v["time_limit_minutes"] or 0) if v else 0,
                             key=f"{prefix}-i")
    required = st.checkbox("Required for course completion", bool(v and v["required_for_completion"]), key=f"{prefix}-r")
    return int(limit), mark, int(minutes), required


def authoring():
    st.title("Assessments")
    flash()
    mine = {c["id"]: c for c in svc.managed_courses(state.user_id) if c["status"] == "published"}
    if not mine:
        st.info("Publish a course before adding an assessment.")
        return
    cid = st.selectbox("Course", list(mine), format_func=lambda i: mine[i]["title"])
    version = svc.latest_version(cid)
    for a in svc.course_assessments(version["id"]):
        v, draft = a["published"], a["draft"]
        with st.container(border=True):
            st.markdown(f"**{md(a['title'])}** · {a['kind']} · published V{v['version_number']}")
            if not draft:
                if st.button("Create new draft version", key=f"draft-{a['id']}"):
                    if act(svc.new_draft, state.user_id, a["id"], ok="Draft copied from the published version."):
                        st.rerun()
                continue
            st.caption(f"Editing draft V{draft['version_number']}. Learners still see V{v['version_number']}.")
            prefix = f"d{draft['id']}"
            rules = rules_editor(prefix, draft)
            questions, rubric = content_editor(a["kind"], prefix, *svc.content(draft["id"]))
            left, right = st.columns(2)
            if left.button("Save draft", key=f"{prefix}-save"):
                if act(svc.save_draft, state.user_id, draft["id"], *rules, questions, rubric, ok="Draft saved."):
                    st.rerun()
            if right.button("Save and publish", key=f"{prefix}-pub", type="primary"):
                if act(svc.save_draft, state.user_id, draft["id"], *rules, questions, rubric):
                    if act(svc.publish_draft, state.user_id, draft["id"], ok="New version published."):
                        st.rerun()

    st.subheader("New assessment")
    n = state.setdefault("new_n", 0)
    kind = st.selectbox("Type", ["quiz", "assignment"], format_func={"quiz": "Auto-graded quiz",
                        "assignment": "Written assignment"}.get, key=f"new{n}-kind")
    title = st.text_input("Title", max_chars=220, key=f"new{n}-title")
    instructions = st.text_area("Instructions", key=f"new{n}-ins")
    rules = rules_editor(f"new{n}")
    questions, rubric = content_editor(kind, f"new{n}-{kind}")
    if st.button("Publish assessment", type="primary"):
        if act(svc.create_assessment, state.user_id, cid, kind, title, instructions, *rules, questions, rubric,
               ok="Assessment published."):
            state.new_n += 1
            st.rerun()


# ---------- assessor ----------
def grading():
    st.title("Assessor workspace")
    flash()
    courses = {c["course_id"]: c["title"] for c in svc.assessor_courses(state.user_id)}
    if not courses:
        st.info("No courses assigned. The Demo Administrator can grade any course.")
        return
    cid = st.selectbox("Course", list(courses), format_func=courses.get)
    queue = {s["id"]: s for s in svc.submissions(state.user_id, cid)}
    if not queue:
        st.info("No assignment submissions yet.")
        return
    tid = st.selectbox("Submission", list(queue), format_func=lambda i: (
        f"{queue[i]['learner']} · {queue[i]['title']} · attempt {queue[i]['attempt_number']} · {queue[i]['status']}"))
    s = queue[tid]
    st.text(s["body_text"])
    previous = svc.latest_grade(tid)
    old = {x["criterion_id"]: x for x in previous["scores"]} if previous else {}
    _, rubric = svc.content(s["assessment_version_id"])
    with st.form(f"grade-{tid}"):
        scores = {}
        for c in rubric:
            o = old.get(c["id"])
            points = st.number_input(f"{c['name']} (max {c['max_points']:g})", 0.0, float(c["max_points"]),
                                     float(o["awarded_points"]) if o else 0.0)
            comment = st.text_input("Comment", (o["assessor_comment"] or "") if o else "", key=f"cm-{tid}-{c['id']}")
            scores[c["id"]] = (points, comment)
        feedback = st.text_area("Overall feedback", (previous["feedback"] or "") if previous else "")
        if st.form_submit_button("Save grade", type="primary"):
            if act(svc.grade, state.user_id, cid, tid, scores, feedback, ok="Grade recorded."):
                st.rerun()


# ---------- navigation ----------
with st.sidebar:
    people = {r["id"]: r["display_name"] for r in query("SELECT * FROM users ORDER BY id")}
    if state.get("pick_user") is not None:
        state.who = state.pop("pick_user")
    state.user_id = st.selectbox("You are", list(people), format_func=people.get, key="who")
    with st.expander("Add a learner"):
        with st.form("add-learner", clear_on_submit=True):
            name = st.text_input("Name", max_chars=120)
            if st.form_submit_button("Add"):
                if new_id := act(svc.add_learner, name):
                    state.pick_user = new_id
                    st.rerun()
    st.caption("Open demo, no login. Everyone shares the same data. Do not enter real personal details.")

mine = svc.roles(state.user_id)
PAGES = {name: st.Page(func, title=title, url_path=name) for name, func, title in (
    ("catalog", catalog, "Course catalog"), ("verify", verify, "Verify certificate"),
    ("learning", my_learning, "My learning"), ("studio", studio, "Course studio"),
    ("assessments", authoring, "Assessments"), ("grading", grading, "Grading"))}
pages = {"EduSphere": [st.Page(home, title="Home", default=True), PAGES["catalog"], PAGES["verify"]]}
if "learner" in mine:
    pages["Learn"] = [PAGES["learning"]]
if mine & NEEDS["studio"]:
    pages["Teach"] = [PAGES["studio"], PAGES["assessments"]]
if mine & NEEDS["grading"]:
    pages["Assess"] = [PAGES["grading"]]
current = st.navigation(pages)
if goto := state.pop("goto", None):
    st.switch_page(PAGES[goto])
current.run()
