"""Business rules ported from EduSphere's Express routers."""
import re
import uuid
from urllib.parse import urlparse

from .db import query, transaction

OPEN = "('active','completed')"


class DomainError(Exception):
    """A rule was broken; the message is safe to show to the user."""


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()


def text(value, limit, label, required=True):
    value = (value or "").strip()
    if (required and not value) or len(value) > limit:
        raise DomainError(f"{label}: enter {'1 to' if required else 'at most'} {limit:,} characters.")
    return value or None


# ---------- people and permissions ----------
def roles(user_id):
    return {r["role"] for r in query("SELECT role FROM user_roles WHERE user_id = ?", (user_id,))}


def add_learner(name):
    name = text(name, 120, "Name")
    with transaction() as conn:
        user_id = conn.execute("INSERT INTO users (display_name) VALUES (?)", (name,)).lastrowid
        conn.execute("INSERT INTO user_roles VALUES (?, 'learner')", (user_id,))
        return user_id


def _require_learner(user_id):
    if "learner" not in roles(user_id):
        raise DomainError("Only learners can do this.")


def can_manage(user_id, course_id):
    mine = roles(user_id)
    if "administrator" in mine:
        return True
    if not mine & {"instructor", "course_author"}:
        return False
    return bool(query("""SELECT 1 FROM courses WHERE id = ? AND owner_id = ? UNION SELECT 1 FROM course_members
        WHERE course_id = ? AND user_id = ? AND role IN ('instructor','course_author')""",
        (course_id, user_id, course_id, user_id)))


def can_assess(user_id, course_id):
    mine = roles(user_id)
    return "administrator" in mine or ("assessor" in mine and bool(query(
        "SELECT 1 FROM course_members WHERE course_id = ? AND user_id = ? AND role = 'assessor'", (course_id, user_id))))


def _require_manager(user_id, course_id):
    if not can_manage(user_id, course_id):
        raise DomainError("You cannot manage this course.")


# ---------- courses ----------
def latest_version(course_id):
    return query("SELECT * FROM course_versions WHERE course_id = ? ORDER BY version_number DESC LIMIT 1", (course_id,))[0]


def catalog():
    return query("""SELECT c.id AS course_id, c.slug, v.id AS version_id, v.title, v.description, v.version_number,
        u.display_name AS instructor FROM courses c JOIN course_versions v ON v.course_id = c.id
        JOIN users u ON u.id = c.owner_id WHERE c.visibility = 'public' AND v.status = 'published'
        ORDER BY v.published_at DESC, v.title""")


def outline(version_id):
    topics = query("SELECT * FROM topics WHERE course_version_id = ? ORDER BY position", (version_id,))
    for topic in topics:
        topic["lessons"] = query("SELECT * FROM lessons WHERE topic_id = ? ORDER BY position", (topic["id"],))
    return topics


def managed_courses(user_id):
    return [c for c in query("""SELECT c.*, v.title, v.status FROM courses c JOIN course_versions v ON v.course_id = c.id
        ORDER BY c.id DESC""") if can_manage(user_id, c["id"])]


def create_course(user_id, title, description):
    if not roles(user_id) & {"instructor", "course_author", "administrator"}:
        raise DomainError("You cannot create courses.")
    title, description = text(title, 220, "Title"), text(description, 10_000, "Description", False)
    slug = (re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:140] or "course") + "-" + uuid.uuid4().hex[:8]
    with transaction() as conn:
        course_id = conn.execute("INSERT INTO courses (slug, owner_id) VALUES (?, ?)", (slug, user_id)).lastrowid
        conn.execute("INSERT INTO course_versions (course_id, version_number, title, description) VALUES (?, 1, ?, ?)",
                     (course_id, title, description))
        return course_id


def _draft(conn, course_id):
    row = one(conn, "SELECT id FROM course_versions WHERE course_id = ? AND status = 'draft'", course_id)
    if not row:
        raise DomainError("This course has no editable draft version.")
    return row["id"]


def add_topic(user_id, course_id, title, description):
    _require_manager(user_id, course_id)
    title, description = text(title, 220, "Topic title"), text(description, 10_000, "Description", False)
    with transaction() as conn:
        version_id = _draft(conn, course_id)
        conn.execute("""INSERT INTO topics (course_version_id, title, description, position) SELECT ?, ?, ?,
            COALESCE(MAX(position), 0) + 1 FROM topics WHERE course_version_id = ?""",
            (version_id, title, description, version_id))


def add_lesson(user_id, course_id, topic_id, title, summary, content_type, body, url, minutes):
    _require_manager(user_id, course_id)
    title = text(title, 220, "Lesson title")
    summary = text(summary, 10_000, "Summary", False)
    body = text(body, 100_000, "Lesson text", content_type == "text")
    url = text(url, 2_000, "Content URL", content_type != "text")
    if url and (urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc):
        raise DomainError("Lesson content URL must be a valid HTTP or HTTPS URL.")
    if minutes and not 1 <= minutes <= 1440:
        raise DomainError("Estimated time must be between 1 and 1,440 minutes.")
    with transaction() as conn:
        version_id = _draft(conn, course_id)
        if not one(conn, "SELECT 1 FROM topics WHERE id = ? AND course_version_id = ?", topic_id, version_id):
            raise DomainError("Topic not found in the current draft.")
        conn.execute("""INSERT INTO lessons (course_version_id, topic_id, title, summary, content_type, body,
            content_url, estimated_minutes, position) SELECT ?, ?, ?, ?, ?, ?, ?, ?,
            COALESCE(MAX(position), 0) + 1 FROM lessons WHERE topic_id = ?""",
            (version_id, topic_id, title, summary, content_type, body, url, minutes or None, topic_id))


def publish_course(user_id, course_id):
    _require_manager(user_id, course_id)
    with transaction() as conn:
        version_id = _draft(conn, course_id)
        if not one(conn, "SELECT 1 FROM lessons WHERE course_version_id = ?", version_id):
            raise DomainError("Add at least one topic and one lesson before publishing.")
        conn.execute("UPDATE course_versions SET status = 'published', published_at = datetime('now') WHERE id = ?",
                     (version_id,))
        conn.execute("UPDATE courses SET visibility = 'public' WHERE id = ?", (course_id,))
        # Upstream's demo setup assigns the demo assessor to the demo instructor's courses.
        conn.execute("""INSERT OR IGNORE INTO course_members SELECT c.id, a.id, 'assessor'
            FROM courses c JOIN users i ON i.id = c.owner_id AND i.email = 'instructor@edusphere.local'
            JOIN users a ON a.email = 'assessor@edusphere.local' WHERE c.id = ?""", (course_id,))


# ---------- learning ----------
def enroll(user_id, course_id):
    _require_learner(user_id)
    with transaction() as conn:
        version = one(conn, """SELECT v.id FROM course_versions v JOIN courses c ON c.id = v.course_id
            WHERE c.id = ? AND c.visibility = 'public' AND v.status = 'published'
            ORDER BY v.version_number DESC""", course_id)
        if not version:
            raise DomainError("This course is not available for enrollment.")
        conn.execute("INSERT OR IGNORE INTO enrollments (user_id, course_id, course_version_id) VALUES (?, ?, ?)",
                     (user_id, course_id, version["id"]))
        row = one(conn, "SELECT id FROM enrollments WHERE user_id = ? AND course_version_id = ?", user_id, version["id"])
        conn.execute("""INSERT OR IGNORE INTO lesson_progress (enrollment_id, lesson_id)
            SELECT ?, id FROM lessons WHERE course_version_id = ?""", (row["id"], version["id"]))
        return row["id"]


def enrollments(user_id):
    return query(f"""SELECT e.*, v.title, v.description, v.version_number,
        (SELECT COUNT(*) FROM lessons l WHERE l.course_version_id = e.course_version_id) AS total,
        (SELECT COUNT(*) FROM lesson_progress p WHERE p.enrollment_id = e.id AND p.status = 'completed') AS done
        FROM enrollments e JOIN course_versions v ON v.id = e.course_version_id
        WHERE e.user_id = ? AND e.status IN {OPEN} ORDER BY e.id DESC""", (user_id,))


def _enrollment(conn, user_id, enrollment_id):
    row = one(conn, f"SELECT * FROM enrollments WHERE id = ? AND user_id = ? AND status IN {OPEN}",
              enrollment_id, user_id)
    if not row:
        raise DomainError("An active enrollment for this course was not found.")
    return row


def lesson_states(enrollment_id):
    return {r["lesson_id"]: r["status"] for r in
            query("SELECT lesson_id, status FROM lesson_progress WHERE enrollment_id = ?", (enrollment_id,))}


def is_locked(enrollment_id, lesson_id):
    return bool(query("""SELECT 1 FROM lesson_prerequisites q WHERE q.lesson_id = ? AND NOT EXISTS (
        SELECT 1 FROM lesson_progress p WHERE p.enrollment_id = ? AND p.lesson_id = q.prerequisite_lesson_id
        AND p.status = 'completed')""", (lesson_id, enrollment_id)))


def set_progress(user_id, enrollment_id, lesson_id, status):
    if status not in ("in_progress", "completed"):
        raise DomainError("Invalid progress status.")
    if is_locked(enrollment_id, lesson_id):
        raise DomainError("Complete the required earlier lesson first.")
    with transaction() as conn:
        e = _enrollment(conn, user_id, enrollment_id)
        if not one(conn, "SELECT 1 FROM lessons WHERE id = ? AND course_version_id = ?", lesson_id, e["course_version_id"]):
            raise DomainError("This lesson does not belong to the enrolled course version.")
        conn.execute("""INSERT INTO lesson_progress VALUES (?, ?, ?) ON CONFLICT (enrollment_id, lesson_id)
            DO UPDATE SET status = CASE WHEN status = 'completed' THEN status ELSE excluded.status END""",
            (enrollment_id, lesson_id, status))
        _sync(conn, enrollment_id)


# ---------- completion and certificates ----------
def _sync(conn, enrollment_id):
    """Recompute eligibility; complete or reopen the enrollment and revoke a stale certificate."""
    e = one(conn, "SELECT * FROM enrollments WHERE id = ?", enrollment_id)
    total = one(conn, "SELECT COUNT(*) FROM lessons WHERE course_version_id = ?", e["course_version_id"])[0]
    done = one(conn, "SELECT COUNT(*) FROM lesson_progress WHERE enrollment_id = ? AND status = 'completed'", enrollment_id)[0]
    required = conn.execute("""SELECT v.id FROM assessment_versions v JOIN assessments a ON a.id = v.assessment_id
        WHERE a.course_version_id = ? AND v.is_published = 1 AND v.required_for_completion = 1
        AND v.version_number = (SELECT MAX(version_number) FROM assessment_versions
            WHERE assessment_id = a.id AND is_published = 1)""", (e["course_version_id"],)).fetchall()
    passed = sum(bool(one(conn, """SELECT 1 FROM attempts WHERE enrollment_id = ? AND assessment_version_id = ?
        AND status = 'graded' AND passed = 1""", enrollment_id, r["id"])) for r in required)
    eligible = total > 0 and done >= total and passed == len(required) and e["status"] in ("active", "completed")
    if eligible and e["status"] != "completed":
        conn.execute("UPDATE enrollments SET status = 'completed', completed_at = datetime('now') WHERE id = ?", (enrollment_id,))
    elif not eligible and e["status"] == "completed":
        conn.execute("UPDATE enrollments SET status = 'active', completed_at = NULL WHERE id = ?", (enrollment_id,))
    if not eligible:
        conn.execute("UPDATE certificates SET revoked_at = datetime('now') WHERE enrollment_id = ? AND revoked_at IS NULL",
                     (enrollment_id,))
    certificate = one(conn, "SELECT * FROM certificates WHERE enrollment_id = ?", enrollment_id)
    return {"eligible": eligible, "lessons": (done, total), "assessments": (passed, len(required)),
            "certificate": dict(certificate) if certificate else None}


def completion(user_id, enrollment_id):
    with transaction() as conn:
        _enrollment(conn, user_id, enrollment_id)
        return _sync(conn, enrollment_id)


def issue_certificate(user_id, enrollment_id):
    _require_learner(user_id)
    state = completion(user_id, enrollment_id)  # committed first so a revocation persists
    if not state["eligible"]:
        raise DomainError("Complete every lesson and pass each required assessment first.")
    with transaction() as conn:
        existing = one(conn, "SELECT * FROM certificates WHERE enrollment_id = ?", enrollment_id)
        if existing:
            if existing["revoked_at"]:
                raise DomainError("A previously issued certificate was revoked. Contact the course administrator.")
            return existing["certificate_number"]
        row = one(conn, """SELECT u.display_name, v.title, v.version_number, strftime('%Y','now') AS year
            FROM enrollments e JOIN users u ON u.id = e.user_id JOIN course_versions v ON v.id = e.course_version_id
            WHERE e.id = ?""", enrollment_id)
        number = f"EDU-{row['year']}-{uuid.uuid4().hex[:12].upper()}"
        conn.execute("""INSERT INTO certificates (enrollment_id, certificate_number, learner_name, course_title,
            course_version) VALUES (?, ?, ?, ?, ?)""",
            (enrollment_id, number, row["display_name"], row["title"], row["version_number"]))
        return number


def verify_certificate(number):
    rows = query("SELECT * FROM certificates WHERE certificate_number = ?", (number.strip(),))
    return rows[0] if rows else None


# ---------- assessment authoring ----------
def _check_content(kind, questions, rubric, limit, pass_mark, minutes):
    if not 1 <= limit <= 20 or not 0 <= pass_mark <= 100 or (minutes and not 1 <= minutes <= 600):
        raise DomainError("Use 1 to 20 attempts, a pass mark of 0 to 100 and a time limit of 1 to 600 minutes.")
    if kind == "quiz":
        if not 1 <= len(questions) <= 100 or rubric:
            raise DomainError("A quiz needs 1 to 100 questions.")
        for q in questions:
            text(q["prompt"], 10_000, "Question prompt")
            correct = sum(bool(o[1]) for o in q["options"])
            if not 0 < q["points"] <= 100_000 or not 2 <= len(q["options"]) <= 12:
                raise DomainError("Each question needs positive points and 2 to 12 options.")
            for option, _ in q["options"]:
                text(option, 2_000, "Option")
            if q["type"] not in ("single_choice", "multiple_choice") or correct < 1 or (
                    q["type"] == "single_choice" and correct != 1):
                raise DomainError("Single-choice needs exactly one correct option; multiple-choice at least one.")
    elif kind == "assignment":
        if questions or not 1 <= len(rubric) <= 30:
            raise DomainError("An assignment needs 1 to 30 rubric criteria.")
        for c in rubric:
            text(c["name"], 180, "Criterion name")
            text(c.get("description"), 4_000, "Criterion description", False)
            if not 0 < c["max_points"] <= 100_000:
                raise DomainError("Each criterion needs positive maximum points.")
    else:
        raise DomainError("Choose quiz or assignment.")


def _write_content(conn, version_id, questions, rubric):
    for i, q in enumerate(questions, 1):
        qid = conn.execute("""INSERT INTO questions (assessment_version_id, question_type, prompt, points, position)
            VALUES (?, ?, ?, ?, ?)""", (version_id, q["type"], q["prompt"].strip(), q["points"], i)).lastrowid
        for j, (option, correct) in enumerate(q["options"], 1):
            conn.execute("INSERT INTO options (question_id, option_text, is_correct, position) VALUES (?, ?, ?, ?)",
                         (qid, option.strip(), int(correct), j))
    for i, c in enumerate(rubric, 1):
        conn.execute("""INSERT INTO rubric_criteria (assessment_version_id, name, description, max_points, position)
            VALUES (?, ?, ?, ?, ?)""", (version_id, c["name"].strip(), c.get("description"), c["max_points"], i))


def content(version_id):
    questions = query("SELECT * FROM questions WHERE assessment_version_id = ? ORDER BY position", (version_id,))
    for q in questions:
        q["options"] = query("SELECT * FROM options WHERE question_id = ? ORDER BY position", (q["id"],))
    return questions, query("SELECT * FROM rubric_criteria WHERE assessment_version_id = ? ORDER BY position", (version_id,))


def create_assessment(user_id, course_id, kind, title, instructions, limit, pass_mark, minutes, required,
                      questions=(), rubric=()):
    _require_manager(user_id, course_id)
    title, instructions = text(title, 220, "Title"), text(instructions, 20_000, "Instructions", False)
    _check_content(kind, questions, rubric, limit, pass_mark, minutes)
    version = latest_version(course_id)
    if version["status"] != "published":
        raise DomainError("Publish the course before adding an assessment.")
    with transaction() as conn:
        aid = conn.execute("INSERT INTO assessments (course_version_id, kind, title, instructions) VALUES (?, ?, ?, ?)",
                           (version["id"], kind, title, instructions)).lastrowid
        vid = conn.execute("""INSERT INTO assessment_versions (assessment_id, version_number, attempt_limit, pass_mark,
            time_limit_minutes, required_for_completion, is_published) VALUES (?, 1, ?, ?, ?, ?, 1)""",
            (aid, limit, pass_mark, minutes or None, int(required))).lastrowid
        _write_content(conn, vid, questions, rubric)
        return aid


def course_assessments(course_version_id):
    rows = query("SELECT * FROM assessments WHERE course_version_id = ? ORDER BY id", (course_version_id,))
    for a in rows:
        versions = query("SELECT * FROM assessment_versions WHERE assessment_id = ? ORDER BY version_number DESC", (a["id"],))
        a["published"] = next((v for v in versions if v["is_published"]), None)
        a["draft"] = next((v for v in versions if not v["is_published"]), None)
    return rows


def _assessment(conn, user_id, assessment_id):
    row = one(conn, """SELECT a.*, v.course_id FROM assessments a JOIN course_versions v ON v.id = a.course_version_id
        WHERE a.id = ?""", assessment_id)
    if not row:
        raise DomainError("Assessment not found.")
    _require_manager(user_id, row["course_id"])
    return row


def new_draft(user_id, assessment_id):
    """Copy the published version forward. Published versions never change."""
    questions_rubric = None
    with transaction() as conn:
        _assessment(conn, user_id, assessment_id)
        last = one(conn, "SELECT * FROM assessment_versions WHERE assessment_id = ? ORDER BY version_number DESC", assessment_id)
        if not last["is_published"]:
            raise DomainError("An unpublished draft already exists.")
        questions_rubric = content(last["id"])
        vid = conn.execute("""INSERT INTO assessment_versions (assessment_id, version_number, attempt_limit, pass_mark,
            time_limit_minutes, required_for_completion) VALUES (?, ?, ?, ?, ?, ?)""",
            (assessment_id, last["version_number"] + 1, last["attempt_limit"], last["pass_mark"],
             last["time_limit_minutes"], last["required_for_completion"])).lastrowid
        questions, rubric = questions_rubric
        _write_content(conn, vid, [{"type": q["question_type"], "prompt": q["prompt"], "points": q["points"],
            "options": [(o["option_text"], o["is_correct"]) for o in q["options"]]} for q in questions], rubric)


def save_draft(user_id, version_id, limit, pass_mark, minutes, required, questions=(), rubric=()):
    with transaction() as conn:
        v = one(conn, "SELECT * FROM assessment_versions WHERE id = ?", version_id)
        a = _assessment(conn, user_id, v["assessment_id"])
        if v["is_published"]:
            raise DomainError("Published assessment versions are immutable.")
        _check_content(a["kind"], questions, rubric, limit, pass_mark, minutes)
        conn.execute("DELETE FROM questions WHERE assessment_version_id = ?", (version_id,))
        conn.execute("DELETE FROM rubric_criteria WHERE assessment_version_id = ?", (version_id,))
        _write_content(conn, version_id, questions, rubric)
        conn.execute("""UPDATE assessment_versions SET attempt_limit = ?, pass_mark = ?, time_limit_minutes = ?,
            required_for_completion = ? WHERE id = ?""", (limit, pass_mark, minutes or None, int(required), version_id))


def publish_draft(user_id, version_id):
    with transaction() as conn:
        v = one(conn, "SELECT * FROM assessment_versions WHERE id = ?", version_id)
        _assessment(conn, user_id, v["assessment_id"])
        conn.execute("UPDATE assessment_versions SET is_published = 1 WHERE id = ?", (version_id,))


# ---------- attempts ----------
ATTEMPT_SQL = """SELECT t.*, v.pass_mark, v.time_limit_minutes, v.version_number, v.assessment_id, a.title, a.kind,
    a.instructions, e.user_id, e.course_id,
    CASE WHEN v.time_limit_minutes IS NULL THEN NULL
         ELSE datetime(t.started_at, '+' || v.time_limit_minutes || ' minutes') END AS expires_at
    FROM attempts t JOIN assessment_versions v ON v.id = t.assessment_version_id
    JOIN assessments a ON a.id = v.assessment_id JOIN enrollments e ON e.id = t.enrollment_id """


def _void_expired(conn):
    conn.execute("""UPDATE attempts SET status = 'voided' WHERE status = 'in_progress' AND id IN (
        SELECT t.id FROM attempts t JOIN assessment_versions v ON v.id = t.assessment_version_id
        WHERE v.time_limit_minutes IS NOT NULL
        AND datetime(t.started_at, '+' || v.time_limit_minutes || ' minutes') <= datetime('now'))""")


def get_attempt(user_id, attempt_id):
    with transaction() as conn:
        _void_expired(conn)
        row = one(conn, ATTEMPT_SQL + "WHERE t.id = ? AND e.user_id = ?", attempt_id, user_id)
    return dict(row) if row else None


def attempts(enrollment_id, assessment_id):
    with transaction() as conn:
        _void_expired(conn)
    return query(ATTEMPT_SQL + "WHERE t.enrollment_id = ? AND v.assessment_id = ? ORDER BY t.id DESC",
                 (enrollment_id, assessment_id))


def start_attempt(user_id, enrollment_id, version_id):
    _require_learner(user_id)
    with transaction() as conn:
        _void_expired(conn)
        e = _enrollment(conn, user_id, enrollment_id)
        v = one(conn, """SELECT v.* FROM assessment_versions v JOIN assessments a ON a.id = v.assessment_id
            WHERE v.id = ? AND a.course_version_id = ? AND v.is_published = 1 AND v.version_number =
            (SELECT MAX(version_number) FROM assessment_versions WHERE assessment_id = a.id AND is_published = 1)""",
            version_id, e["course_version_id"])
        if not v:
            raise DomainError("This assessment is not available.")
        running = one(conn, """SELECT id FROM attempts WHERE enrollment_id = ? AND assessment_version_id = ?
            AND status = 'in_progress'""", enrollment_id, version_id)
        if running:
            return running["id"]
        used = one(conn, "SELECT COUNT(*) FROM attempts WHERE enrollment_id = ? AND assessment_version_id = ?",
                   enrollment_id, version_id)[0]
        if used >= v["attempt_limit"]:
            raise DomainError("You have used all attempts allowed for this assessment.")
        return conn.execute("INSERT INTO attempts (enrollment_id, assessment_version_id, attempt_number) VALUES (?, ?, ?)",
                            (enrollment_id, version_id, used + 1)).lastrowid


def submit_attempt(user_id, attempt_id, answers=None, body_text=None):
    """answers: {question_id: [option_id, ...]}. Quizzes are graded here; assignments wait for an assessor."""
    attempt = get_attempt(user_id, attempt_id)  # also voids it if the deadline passed
    if not attempt:
        raise DomainError("Attempt not found.")
    with transaction() as conn:
        status = one(conn, "SELECT status FROM attempts WHERE id = ?", attempt_id)["status"]
        if status != "in_progress":
            raise DomainError("This attempt is closed: already submitted or out of time.")
        if attempt["kind"] == "assignment":
            conn.execute("UPDATE attempts SET status = 'submitted', body_text = ? WHERE id = ?",
                         (text(body_text, 100_000, "Your response"), attempt_id))
        else:
            questions, _ = content(attempt["assessment_version_id"])
            score = maximum = 0
            for q in questions:
                chosen = set((answers or {}).get(q["id"], []))
                if chosen - {o["id"] for o in q["options"]}:
                    raise DomainError("Answers must reference options from this assessment.")
                maximum += q["points"]
                if chosen == {o["id"] for o in q["options"] if o["is_correct"]}:
                    score += q["points"]
            passed = maximum > 0 and score / maximum * 100 >= attempt["pass_mark"]
            conn.execute("UPDATE attempts SET status = 'graded', score = ?, max_score = ?, passed = ? WHERE id = ?",
                         (score, maximum, int(passed), attempt_id))
        _sync(conn, attempt["enrollment_id"])


# ---------- grading ----------
def assessor_courses(user_id):
    return [c for c in catalog() if can_assess(user_id, c["course_id"])]


def submissions(user_id, course_id):
    if not can_assess(user_id, course_id):
        raise DomainError("You are not assigned to assess this course.")
    return query("""SELECT t.*, u.display_name AS learner, a.title FROM attempts t
        JOIN enrollments e ON e.id = t.enrollment_id JOIN users u ON u.id = e.user_id
        JOIN assessment_versions v ON v.id = t.assessment_version_id JOIN assessments a ON a.id = v.assessment_id
        WHERE e.course_id = ? AND a.kind = 'assignment' AND t.status IN ('submitted','graded') ORDER BY t.id""", (course_id,))


def latest_grade(attempt_id):
    rows = query("SELECT * FROM grade_records WHERE attempt_id = ? ORDER BY revision_number DESC LIMIT 1", (attempt_id,))
    if not rows:
        return None
    rows[0]["scores"] = query("""SELECT s.*, c.name, c.max_points FROM grade_rubric_scores s
        JOIN rubric_criteria c ON c.id = s.criterion_id WHERE s.grade_record_id = ? ORDER BY c.position""", (rows[0]["id"],))
    return rows[0]


def grade(user_id, course_id, attempt_id, scores, feedback):
    """scores: {criterion_id: (points, comment)}. Every grade is a new revision."""
    if not can_assess(user_id, course_id):
        raise DomainError("You are not assigned to assess this course.")
    feedback = text(feedback, 20_000, "Feedback", False)
    with transaction() as conn:
        t = one(conn, ATTEMPT_SQL + "WHERE t.id = ? AND e.course_id = ?", attempt_id, course_id)
        if not t or t["kind"] != "assignment" or t["status"] not in ("submitted", "graded"):
            raise DomainError("This assignment submission is not ready for grading.")
        criteria = conn.execute("SELECT * FROM rubric_criteria WHERE assessment_version_id = ?",
                                (t["assessment_version_id"],)).fetchall()
        if set(scores) != {c["id"] for c in criteria} or any(
                not 0 <= scores[c["id"]][0] <= c["max_points"] for c in criteria):
            raise DomainError("Give one score per criterion, within its maximum points.")
        total, maximum = sum(s[0] for s in scores.values()), sum(c["max_points"] for c in criteria)
        revision = one(conn, "SELECT COUNT(*) FROM grade_records WHERE attempt_id = ?", attempt_id)[0] + 1
        gid = conn.execute("""INSERT INTO grade_records (attempt_id, grader_id, revision_number, total_score,
            maximum_score, feedback) VALUES (?, ?, ?, ?, ?, ?)""",
            (attempt_id, user_id, revision, total, maximum, feedback)).lastrowid
        for cid, (points, comment) in scores.items():
            conn.execute("INSERT INTO grade_rubric_scores VALUES (?, ?, ?, ?)",
                         (gid, cid, points, text(comment, 4_000, "Comment", False)))
        conn.execute("UPDATE attempts SET status = 'graded', score = ?, max_score = ?, passed = ? WHERE id = ?",
                     (total, maximum, int(total / maximum * 100 >= t["pass_mark"]), attempt_id))
        _sync(conn, t["enrollment_id"])
