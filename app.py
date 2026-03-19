#import necessary libraries
import os
import xml.etree.ElementTree as ET
import random
from flask import Flask, request, render_template, send_file, redirect, url_for, flash, abort
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy #life saver :)
from math import ceil
import logging
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

app.config['SECRET_KEY'] = 'a_very_secret_and_secure_key_that_you_should_change'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///kanji_app_users.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=30)
app.config['REMEMBER_COOKIE_HTTPONLY'] = True

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

#I hate this function
FONT_FILENAME = "ipaexg.ttf"
base_dir = os.path.dirname(os.path.abspath(__file__))
FONT_FILE_PATH = os.path.join(base_dir, FONT_FILENAME)
KANJIDIC_XML_FILE = os.path.join(base_dir, "kanjidic2.xml")

#establishing the page number for PDF or kanji test 
class PDFWithFooter(FPDF): 
    def footer(self):
        self.set_y(-15)
        font_name = getattr(self, 'current_font_name', 'Arial')
        style = 'I' if font_name == 'Arial' else ''
        self.set_font(font_name, style, 8)
        self.cell(0, 10, f'Page {self.page_no()}/{{nb}}', 0, 0, 'C')

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    students = db.relationship('Student', backref='teacher', lazy=True, cascade="all, delete-orphan")
    reminders = db.relationship('Reminder', backref='user', lazy=True, cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(100), nullable=False)
    jlpt_level = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.String(20), nullable=False, default=lambda: datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S'))
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    tests = db.relationship('GeneratedTest', backref='student', lazy=True, cascade="all, delete-orphan")
    assessments = db.relationship('TeacherAssessment', backref='student', lazy=True, cascade="all, delete-orphan")

class GeneratedTest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    jlpt_level_tested = db.Column(db.Integer, nullable=False)
    kanji_list = db.Column(db.Text, nullable=False)
    test_date = db.Column(db.String(20), nullable=False, default=lambda: datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S.%f'))
    score = db.Column(db.Integer, nullable=True)
    max_score = db.Column(db.Integer, nullable=True)

class TeacherAssessment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    notes = db.Column(db.Text, nullable=False)
    assessment_date = db.Column(db.String(20), nullable=False, default=lambda: datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S.%f'))

class Reminder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    test_name = db.Column(db.String(200), nullable=False)
    test_date = db.Column(db.DateTime, nullable=False)
    reminder_date = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

#loading the kanjidic data into the website
parsed_kanji_data = {}
def load_kanjidic_data():
    global parsed_kanji_data
    if parsed_kanji_data: return
    try:
        if not os.path.exists(KANJIDIC_XML_FILE):
            app.logger.error(f"Kanjidic2 XML file not found: {KANJIDIC_XML_FILE}")
            return
        tree = ET.parse(KANJIDIC_XML_FILE)
        root = tree.getroot()
        for char_node in root.findall('character'):
            literal = char_node.find('literal').text
            meanings, onyomi, kunyomi, jlpt = [], [], [], None
            reading_meaning_node = char_node.find('reading_meaning')
            if reading_meaning_node:
                for rmgroup in reading_meaning_node.findall('rmgroup'):
                    for r in rmgroup.findall('reading'):
                        r_type = r.get('r_type')
                        if r_type == 'ja_on': onyomi.append(r.text)
                        elif r_type == 'ja_kun': kunyomi.append(r.text)
                    for m in rmgroup.findall('meaning'):
                        if not m.get('m_lang') or m.get('m_lang') == 'en': meanings.append(m.text)
            misc_node = char_node.find('misc')
            if misc_node:
                jlpt_node = misc_node.find('jlpt')
                if jlpt_node is not None: jlpt = jlpt_node.text
            if literal:
                parsed_kanji_data[literal] = { "meanings": meanings, "onyomi": onyomi, "kunyomi": kunyomi, "jlpt_level": int(jlpt) if jlpt and jlpt.isdigit() else None }
        app.logger.info(f"Successfully parsed {len(parsed_kanji_data)} Kanji characters.")
    except Exception as e:
        app.logger.error(f"Error loading Kanjidic2 data: {e}", exc_info=True)

#setting up the pdf for creation
def create_kanji_test_pdf(student, kanji_list, options):
    test_title = f"Kanji Test for {student.name} (N{student.jlpt_level})"
    app.logger.info(f"--- Creating PDF for '{test_title}' ---")
    
    pdf = PDFWithFooter()
    pdf.alias_nb_pages()
    pdf.add_page()

    INTERNAL_FONT_NAME = "JapaneseFont"
    
    app.logger.info(f"Checking for font file at: {FONT_FILE_PATH}")
    if not os.path.exists(FONT_FILE_PATH):
        app.logger.error(f"CRITICAL FONT ERROR: Font file not found at the checked path. Cannot generate PDF.")
        flash("Server error: Japanese font file is missing. PDF generation failed.", "error")
        return None

    try:
        pdf.add_font(INTERNAL_FONT_NAME, "", FONT_FILE_PATH)
        pdf.current_font_name = INTERNAL_FONT_NAME
        app.logger.info(f"Successfully added font: {FONT_FILENAME}")
    except Exception as e:
        app.logger.error(f"CRITICAL FONT ERROR: Failed to add font '{FONT_FILENAME}': {e}.", exc_info=True)
        flash("Server error: Could not load Japanese font. PDF generation failed.", "error")
        return None

    pdf.set_font(INTERNAL_FONT_NAME, '', 16)
    pdf.cell(0, 10, test_title, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
    pdf.ln(10)

    for i, kanji_char in enumerate(kanji_list):
        details = parsed_kanji_data.get(kanji_char, {})
        
        pdf.set_font(INTERNAL_FONT_NAME, '', 18)
        pdf.cell(0, 12, f"{i+1}. {kanji_char}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        
        pdf.set_font(INTERNAL_FONT_NAME, '', 12)
        
        if not details:
            pdf.multi_cell(0, 8, "   (Details not found in dictionary)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        else:
            if options.get('ask_meanings'):
                pdf.multi_cell(0, 10, "   a) 意味 (Meaning):", new_x=XPos.LMARGIN, new_y=YPos.NEXT); pdf.ln(8)
            if options.get('ask_kunyomi'):
                pdf.multi_cell(0, 10, "   b) 訓読み (Kun'yomi):", new_x=XPos.LMARGIN, new_y=YPos.NEXT); pdf.ln(8)
            if options.get('ask_onyomi'):
                pdf.multi_cell(0, 10, "   c) 音読み (On'yomi):", new_x=XPos.LMARGIN, new_y=YPos.NEXT); pdf.ln(8)
        pdf.ln(5)

    instance_path = os.path.join(os.path.dirname(__file__), "instance")
    os.makedirs(instance_path, exist_ok=True)
    output_filename = f"test_{student.id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.pdf"
    output_path = os.path.join(instance_path, output_filename)
    
    try:
        pdf.output(output_path)
        app.logger.info(f"PDF generated successfully at {output_path}")
        return output_path
    except Exception as e:
        app.logger.error(f"Failed to output PDF file: {e}", exc_info=True)
        return None

@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated: return redirect(url_for('students_page'))
    if request.method == "POST":
        email, password = request.form.get("email"), request.form.get("password")
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user, remember=True); flash("Logged in successfully!", "success")
            return redirect(url_for('students_page'))
        else:
            flash("Invalid email or password.", "error")
    return render_template("login.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated: return redirect(url_for('students_page'))
    if request.method == "POST":
        email, password, password2 = request.form.get("email"), request.form.get("password"), request.form.get("password2")
        if password != password2:
            flash("Passwords do not match.", "error"); return redirect(url_for('signup'))
        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "warning"); return redirect(url_for('signup'))
        new_user = User(email=email); new_user.set_password(password)
        db.session.add(new_user); db.session.commit()
        flash("Account created! Please log in.", "success"); return redirect(url_for('login'))
    return render_template("signup.html")

@app.route("/logout")
@login_required
def logout():
    logout_user(); flash("You have been logged out.", "success"); return redirect(url_for('landing'))

@app.route("/")
def landing(): return render_template("landing.html")

@app.route("/students")
@login_required
def students_page():
    all_students = Student.query.filter_by(user_id=current_user.id).order_by(Student.name).all()
    return render_template("student_database.html", students=all_students)

@app.route("/add-student", methods=["POST"])
@login_required
def add_student():
    name, email, jlpt_level = request.form.get("name"), request.form.get("email"), request.form.get("jlpt_level")
    new_student = Student(name=name, email=email, jlpt_level=int(jlpt_level), user_id=current_user.id)
    db.session.add(new_student); db.session.commit()
    flash(f"Student '{name}' added successfully!", "success")
    return redirect(url_for('students_page'))

@app.route("/student/<int:student_id>")
@login_required
def student_record_page(student_id):
    student = Student.query.get_or_404(student_id)
    if student.user_id != current_user.id: abort(403)
    tests = GeneratedTest.query.filter_by(student_id=student_id).order_by(GeneratedTest.test_date.desc()).all()
    assessments = TeacherAssessment.query.filter_by(student_id=student_id).order_by(TeacherAssessment.assessment_date.desc()).all()
    total_tests = len(tests)
    graded_tests = [t for t in tests if t.score is not None and t.max_score is not None and t.max_score > 0]
    avg_score = (sum((t.score / t.max_score) * 100 for t in graded_tests) / len(graded_tests)) if graded_tests else None
    return render_template("student_record.html", student=student, generated_tests=tests, 
                           teacher_assessments=assessments, total_tests_taken=total_tests, average_score=avg_score)

@app.route("/generator")
@login_required
def generator_page():
    students = Student.query.filter_by(user_id=current_user.id).order_by(Student.name).all()
    return render_template("generator.html", students=students)

@app.route("/generate-test-for-student", methods=["POST"])
@login_required
def generate_test_for_selected_student():
    student_id = request.form.get("student_id")
    if not student_id:
        flash("Please select a student.", "error")
        return redirect(url_for('generator_page'))

    student = Student.query.get_or_404(student_id)
    if student.user_id != current_user.id: abort(403)

    kanji_for_level = [k for k, v in parsed_kanji_data.items() if v.get('jlpt_level') == student.jlpt_level]
    if not kanji_for_level:
        flash(f"No Kanji found for N{student.jlpt_level}. Cannot generate test.", "warning")
        return redirect(url_for('generator_page'))

    num_kanji_to_test = min(len(kanji_for_level), 20)
    selected_kanji = random.sample(kanji_for_level, num_kanji_to_test)
    options = {'ask_meanings': request.form.get('ask_meanings') == 'true', 'ask_kunyomi': request.form.get('ask_kunyomi') == 'true', 'ask_onyomi': request.form.get('ask_onyomi') == 'true'}
    
    pdf_path = create_kanji_test_pdf(student, selected_kanji, options)
    if not pdf_path:
        return redirect(url_for('generator_page'))

    new_test = GeneratedTest(student_id=student.id, jlpt_level_tested=student.jlpt_level, kanji_list=",".join(selected_kanji))
    db.session.add(new_test); db.session.commit()
    flash(f"New test generated for {student.name}.", "success")
    return send_file(pdf_path, as_attachment=True, download_name=os.path.basename(pdf_path))

@app.route("/kanji-browser")
def kanji_browser_page():
    page = request.args.get('page', 1, type=int)
    jlpt_filter = request.args.get('jlpt_filter', type=str)
    per_page = 50
    
    items = list(parsed_kanji_data.items())
    
    active_jlpt_filter_val = None
    if jlpt_filter and jlpt_filter.isdigit():
        active_jlpt_filter_val = int(jlpt_filter)
        items = [item for item in items if item[1].get('jlpt_level') == active_jlpt_filter_val]
    elif jlpt_filter == 'none':
        active_jlpt_filter_val = 'none'
        items = [item for item in items if item[1].get('jlpt_level') is None]

    total_items = len(items)
    total_pages = ceil(total_items / per_page)
    paginated_items = items[(page - 1) * per_page:page * per_page]
    
    kanji_items_for_template = [{'character': k, 'details': v} for k, v in paginated_items]

    return render_template("kanji_browser.html", kanji_page_items=kanji_items_for_template,
                           total_pages=total_pages, current_page=page,
                           active_jlpt_filter=active_jlpt_filter_val, total_kanji_in_view=total_items)

@app.route("/record-score/<int:test_id>", methods=["POST"])
@login_required
def record_score_route(test_id):
    test = GeneratedTest.query.get_or_404(test_id)
    if test.student.user_id != current_user.id: abort(403)
    try:
        score = int(request.form.get("score"))
        max_score = int(request.form.get("max_score"))
        if score < 0 or max_score <= 0 or score > max_score:
             flash("Invalid score values. Max score must be greater than 0.", "error")
        else:
            test.score = score
            test.max_score = max_score
            db.session.commit()
            flash("Score updated!", "success")
    except (ValueError, TypeError):
        flash("Score and Max Score must be valid numbers.", "error")
    return redirect(url_for('student_record_page', student_id=test.student_id))

@app.route("/add-assessment/<int:student_id>", methods=["POST"])
@login_required
def add_assessment_route(student_id):
    student = Student.query.get_or_404(student_id)
    if student.user_id != current_user.id: abort(403)
    notes = request.form.get("assessment_notes")
    if not notes or not notes.strip():
        flash("Assessment notes cannot be empty.", "error")
    else:
        new_assessment = TeacherAssessment(student_id=student.id, notes=notes)
        db.session.add(new_assessment); db.session.commit()
        flash("Assessment added.", "success")
    return redirect(url_for('student_record_page', student_id=student.id))

@app.route("/reminders")
@login_required
def reminder_page():
    reminders = Reminder.query.filter_by(user_id=current_user.id).order_by(Reminder.test_date.asc()).all()
    return render_template("reminder.html", reminders=reminders)

@app.route("/add-reminder", methods=["POST"])
@login_required
def add_reminder():
    test_name = request.form.get("test_name")
    test_date_str = request.form.get("test_date")
    lead_time_days = int(request.form.get("reminder_lead_time", 1))
    if not test_name or not test_date_str:
        flash("Test name and date are required.", "error")
        return redirect(url_for('reminder_page'))
    try:
        test_date = datetime.strptime(test_date_str, '%Y-%m-%d')
        reminder_date = test_date - timedelta(days=lead_time_days)
        new_reminder = Reminder(user_id=current_user.id, test_name=test_name, test_date=test_date, reminder_date=reminder_date)
        db.session.add(new_reminder); db.session.commit()
        flash("Reminder set successfully!", "success")
    except ValueError:
        flash("Invalid date format.", "error")
    return redirect(url_for('reminder_page'))

@app.route("/delete-reminder/<int:reminder_id>", methods=["POST"])
@login_required
def delete_reminder(reminder_id):
    reminder = Reminder.query.get_or_404(reminder_id)
    if reminder.user_id != current_user.id: abort(403)
    db.session.delete(reminder); db.session.commit()
    flash("Reminder deleted.", "success")
    return redirect(url_for('reminder_page'))
    
with app.app_context():
    load_kanjidic_data()
    db.create_all()

if __name__ == "__main__":
    app.run(debug=True)

