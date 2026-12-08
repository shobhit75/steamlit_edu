INSERT INTO users (id, email, display_name) VALUES
 (1,'learner@edusphere.local','Demo Learner'), (2,'instructor@edusphere.local','Demo Instructor'),
 (3,'assessor@edusphere.local','Demo Assessor'), (4,'admin@edusphere.local','Demo Administrator');
INSERT INTO user_roles VALUES (1,'learner'), (2,'instructor'), (3,'assessor'), (4,'administrator');
INSERT INTO courses VALUES (1,'sample-data-literacy',2,'public');
INSERT INTO course_members VALUES (1,3,'assessor');
INSERT INTO course_versions VALUES (1,1,1,'Data Literacy Basics','A synthetic starter course used to verify the EduSphere learning data model.','published',datetime('now'));
INSERT INTO topics VALUES (1,1,'Getting started','Understand the basic learning workflow.',1);
INSERT INTO lessons VALUES (1,1,1,'What is data literacy?','A short introduction to working with information.','text','Data literacy is the ability to read, understand, question, and communicate with data. This is synthetic sample lesson content.',NULL,NULL,1);
INSERT INTO assessments VALUES (1,1,'quiz','Data literacy check','Choose the best answer.');
INSERT INTO assessment_versions VALUES (1,1,1,2,60,NULL,0,1);
INSERT INTO questions VALUES (1,1,'single_choice','Which action best describes data literacy?',1,1);
INSERT INTO options (question_id, option_text, is_correct, position) VALUES
 (1,'Only memorizing spreadsheet shortcuts',0,1), (1,'Reading, questioning, and communicating with data',1,2),
 (1,'Avoiding evidence when making decisions',0,3);
INSERT INTO enrollments (id, user_id, course_id, course_version_id) VALUES (1,1,1,1);
INSERT INTO lesson_progress (enrollment_id, lesson_id) VALUES (1,1);
