# EduSphere (Streamlit edition)

A single-app Streamlit port of [EduSphere](https://github.com/shobhit75/EduSphere), based on `main` at `611fb9c`.
No login: pick a person in the sidebar.

## Run

    pip install -r requirements.txt
    streamlit run app.py

## Deploy on Streamlit Community Cloud

At https://share.streamlit.io create an app from this repository, branch `main`, main file `app.py`. No secrets needed.

## Demo people

| Person | Can do |
|---|---|
| Demo Learner (or one you add) | Enroll, study, take assessments, get certificates |
| Demo Instructor | Create and publish courses, author and version assessments |
| Demo Assessor | Grade assignments on the sample course and the Demo Instructor's courses |
| Demo Administrator | Manage and grade every course |

There is no screen for assigning assessors. Grade courses created by anyone else as the administrator.

## Differences from the original

- Next.js, Express and FastAPI are replaced by one Streamlit app; PostgreSQL by SQLite (created and seeded on first run).
- Registration, passwords and sessions are removed.
- Tables the product does not use yet (notifications, audit log, outbox) are omitted, as is the analytics health service.
- Quiz and rubric authoring uses simpler forms (one option per line, `*` marks a correct one).

## Limitations

Open demo: any visitor can act as anyone and all share one database. On Streamlit Community Cloud the data
resets when the app restarts. Use synthetic data only.

## Tests

    pip install pytest
    python -m pytest
