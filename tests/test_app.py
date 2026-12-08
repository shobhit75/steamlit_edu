from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import services as svc
from core.db import init_db, query, transaction

APP = str(Path(__file__).parent.parent / "app.py")
LEARNER, INSTRUCTOR, ASSESSOR = 1, 2, 3


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUSPHERE_DB", str(tmp_path / "test.db"))
    init_db()


def rubric_assignment(required=True, minutes=0):
    return svc.create_assessment(INSTRUCTOR, 1, "assignment", "Essay", "", 2, 60, minutes, required,
                                 rubric=[{"name": "Clarity", "max_points": 10}])


def version(assessment_id):
    return svc.course_assessments(1)[assessment_id - 1]["published"]["id"]


def test_grade_certificate_and_revocation():
    aid = rubric_assignment()
    svc.set_progress(LEARNER, 1, 1, "completed")
    with pytest.raises(svc.DomainError):
        svc.issue_certificate(LEARNER, 1)
    attempt = svc.start_attempt(LEARNER, 1, version(aid))
    svc.submit_attempt(LEARNER, attempt, body_text="My answer")
    criterion = svc.content(version(aid))[1][0]["id"]
    with pytest.raises(svc.DomainError):
        svc.grade(INSTRUCTOR, 1, attempt, {criterion: (8, "")}, "")  # not an assessor
    with pytest.raises(svc.DomainError):
        svc.grade(ASSESSOR, 1, attempt, {criterion: (11, "")}, "")
    svc.grade(ASSESSOR, 1, attempt, {criterion: (8, "good")}, "Well done")
    number = svc.issue_certificate(LEARNER, 1)
    assert svc.issue_certificate(LEARNER, 1) == number
    assert not svc.verify_certificate(number)["revoked_at"]
    svc.grade(ASSESSOR, 1, attempt, {criterion: (2, "")}, "")  # regrade to a fail
    assert svc.verify_certificate(number)["revoked_at"]
    assert svc.latest_grade(attempt)["revision_number"] == 2


def test_quiz_scoring_and_attempt_limit():
    correct = next(o["id"] for o in svc.content(1)[0][0]["options"] if o["is_correct"])
    first = svc.start_attempt(LEARNER, 1, 1)
    svc.submit_attempt(LEARNER, first, {1: []})
    assert not svc.get_attempt(LEARNER, first)["passed"]
    second = svc.start_attempt(LEARNER, 1, 1)
    svc.submit_attempt(LEARNER, second, {1: [correct]})
    assert svc.get_attempt(LEARNER, second)["passed"]
    with pytest.raises(svc.DomainError):
        svc.start_attempt(LEARNER, 1, 1)


def test_deadline_and_prerequisite():
    aid = rubric_assignment(minutes=1)
    attempt = svc.start_attempt(LEARNER, 1, version(aid))
    with transaction() as conn:
        conn.execute("UPDATE attempts SET started_at = datetime('now', '-2 minutes')")
        conn.execute("INSERT INTO lessons (id, course_version_id, topic_id, title, body, position) VALUES (2,1,1,'Two','x',2)")
        conn.execute("INSERT INTO lesson_prerequisites VALUES (2, 1)")
    with pytest.raises(svc.DomainError):
        svc.submit_attempt(LEARNER, attempt, body_text="late")
    assert svc.get_attempt(LEARNER, attempt)["status"] == "voided"
    with pytest.raises(svc.DomainError):
        svc.set_progress(LEARNER, 1, 2, "completed")


def test_published_versions_do_not_change():
    svc.new_draft(INSTRUCTOR, 1)
    draft = svc.course_assessments(1)[0]["draft"]["id"]
    svc.save_draft(INSTRUCTOR, draft, 3, 50, 0, False, [{"prompt": "New?", "type": "single_choice", "points": 1,
                                                         "options": [("a", True), ("b", False)]}])
    assert svc.content(1)[0][0]["prompt"].startswith("Which")
    with pytest.raises(svc.DomainError):
        svc.save_draft(INSTRUCTOR, 1, 3, 50, 0, False, [])
    svc.publish_draft(INSTRUCTOR, draft)
    with pytest.raises(svc.DomainError):
        svc.start_attempt(LEARNER, 1, 1)  # superseded version


def test_demo_assessor_gets_new_instructor_courses():
    course = svc.create_course(INSTRUCTOR, "New", "")
    svc.add_topic(INSTRUCTOR, course, "T", "")
    topic = query("SELECT MAX(id) AS id FROM topics")[0]["id"]
    svc.add_lesson(INSTRUCTOR, course, topic, "L", "", "text", "body", "", 0)
    svc.publish_course(INSTRUCTOR, course)
    assert svc.can_assess(ASSESSOR, course)


def test_ui_loads():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
