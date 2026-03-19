/* avoid errors, dropping any table if the data exists */
DROP TABLE IF EXISTS students;
DROP TABLE IF EXISTS generated_tests;
DROP TABLE IF EXISTS teacher_assessments;

CREATE TABLE students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    jlpt_level INTEGER NOT NULL, 
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE generated_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    test_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    jlpt_level_tested INTEGER NOT NULL,
    kanji_list_json TEXT NOT NULL, 
    pdf_filename TEXT,
    score INTEGER, 
    max_score INTEGER, 
    FOREIGN KEY (student_id) REFERENCES students (id)
);

CREATE TABLE teacher_assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    assessment_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    notes TEXT NOT NULL,
    FOREIGN KEY (student_id) REFERENCES students (id)
);
