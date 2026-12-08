-- SQLite port of EduSphere's PostgreSQL migrations (tables the product uses).
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, display_name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_roles (user_id INTEGER NOT NULL REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('learner','instructor','course_author','assessor','administrator')),
  PRIMARY KEY (user_id, role));
CREATE TABLE IF NOT EXISTS courses (id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, owner_id INTEGER NOT NULL REFERENCES users(id),
  visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private','public')));
CREATE TABLE IF NOT EXISTS course_members (course_id INTEGER NOT NULL REFERENCES courses(id), user_id INTEGER NOT NULL REFERENCES users(id),
  role TEXT NOT NULL CHECK (role IN ('instructor','course_author','assessor')), PRIMARY KEY (course_id, user_id, role));
CREATE TABLE IF NOT EXISTS course_versions (id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id),
  version_number INTEGER NOT NULL, title TEXT NOT NULL, description TEXT,
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')), published_at TEXT,
  UNIQUE (course_id, version_number));
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY, course_version_id INTEGER NOT NULL REFERENCES course_versions(id),
  title TEXT NOT NULL, description TEXT, position INTEGER NOT NULL, UNIQUE (course_version_id, position));
CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY, course_version_id INTEGER NOT NULL REFERENCES course_versions(id),
  topic_id INTEGER NOT NULL REFERENCES topics(id), title TEXT NOT NULL, summary TEXT,
  content_type TEXT NOT NULL DEFAULT 'text' CHECK (content_type IN ('text','video','file','external')),
  body TEXT, content_url TEXT, estimated_minutes INTEGER, position INTEGER NOT NULL, UNIQUE (topic_id, position));
CREATE TABLE IF NOT EXISTS lesson_prerequisites (lesson_id INTEGER NOT NULL REFERENCES lessons(id),
  prerequisite_lesson_id INTEGER NOT NULL REFERENCES lessons(id), PRIMARY KEY (lesson_id, prerequisite_lesson_id),
  CHECK (lesson_id <> prerequisite_lesson_id));
CREATE TABLE IF NOT EXISTS enrollments (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  course_id INTEGER NOT NULL REFERENCES courses(id), course_version_id INTEGER NOT NULL REFERENCES course_versions(id),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','completed','cancelled','expired')),
  completed_at TEXT, UNIQUE (user_id, course_version_id));
CREATE TABLE IF NOT EXISTS lesson_progress (enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
  lesson_id INTEGER NOT NULL REFERENCES lessons(id),
  status TEXT NOT NULL DEFAULT 'not_started' CHECK (status IN ('not_started','in_progress','completed')),
  PRIMARY KEY (enrollment_id, lesson_id));
CREATE TABLE IF NOT EXISTS assessments (id INTEGER PRIMARY KEY, course_version_id INTEGER NOT NULL REFERENCES course_versions(id),
  kind TEXT NOT NULL CHECK (kind IN ('quiz','assignment')), title TEXT NOT NULL, instructions TEXT);
CREATE TABLE IF NOT EXISTS assessment_versions (id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL REFERENCES assessments(id),
  version_number INTEGER NOT NULL, attempt_limit INTEGER NOT NULL CHECK (attempt_limit > 0),
  pass_mark REAL NOT NULL CHECK (pass_mark BETWEEN 0 AND 100), time_limit_minutes INTEGER,
  required_for_completion INTEGER NOT NULL DEFAULT 0, is_published INTEGER NOT NULL DEFAULT 0,
  UNIQUE (assessment_id, version_number));
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, assessment_version_id INTEGER NOT NULL REFERENCES assessment_versions(id),
  question_type TEXT NOT NULL CHECK (question_type IN ('single_choice','multiple_choice')), prompt TEXT NOT NULL,
  points REAL NOT NULL CHECK (points > 0), position INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS options (id INTEGER PRIMARY KEY, question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  option_text TEXT NOT NULL, is_correct INTEGER NOT NULL DEFAULT 0, position INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rubric_criteria (id INTEGER PRIMARY KEY, assessment_version_id INTEGER NOT NULL REFERENCES assessment_versions(id),
  name TEXT NOT NULL, description TEXT, max_points REAL NOT NULL CHECK (max_points > 0), position INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
  assessment_version_id INTEGER NOT NULL REFERENCES assessment_versions(id), attempt_number INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress','submitted','graded','voided')),
  started_at TEXT NOT NULL DEFAULT (datetime('now')), body_text TEXT, score REAL, max_score REAL, passed INTEGER,
  UNIQUE (enrollment_id, assessment_version_id, attempt_number));
CREATE TABLE IF NOT EXISTS grade_records (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts(id),
  grader_id INTEGER NOT NULL REFERENCES users(id), revision_number INTEGER NOT NULL, total_score REAL NOT NULL,
  maximum_score REAL NOT NULL, feedback TEXT, UNIQUE (attempt_id, revision_number));
CREATE TABLE IF NOT EXISTS grade_rubric_scores (grade_record_id INTEGER NOT NULL REFERENCES grade_records(id),
  criterion_id INTEGER NOT NULL REFERENCES rubric_criteria(id), awarded_points REAL NOT NULL, assessor_comment TEXT,
  PRIMARY KEY (grade_record_id, criterion_id));
CREATE TABLE IF NOT EXISTS certificates (id INTEGER PRIMARY KEY, enrollment_id INTEGER NOT NULL UNIQUE REFERENCES enrollments(id),
  certificate_number TEXT NOT NULL UNIQUE, issued_at TEXT NOT NULL DEFAULT (datetime('now')), revoked_at TEXT,
  learner_name TEXT NOT NULL, course_title TEXT NOT NULL, course_version INTEGER NOT NULL);
