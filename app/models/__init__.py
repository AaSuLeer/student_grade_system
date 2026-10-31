from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


class TimestampMixin:
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)
    is_active_account = db.Column(db.Boolean, default=True, nullable=False)

    student = db.relationship("Student", back_populates="user", uselist=False)
    teacher = db.relationship("Teacher", back_populates="user", uselist=False)
    admin = db.relationship("Admin", back_populates="user", uselist=False)

    __table_args__ = (
        db.CheckConstraint("role in ('student', 'teacher', 'admin')", name="ck_users_role"),
    )

    def get_id(self):
        return str(self.user_id)

    @property
    def is_active(self):
        return self.is_active_account

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class College(TimestampMixin, db.Model):
    __tablename__ = "colleges"

    college_id = db.Column(db.Integer, primary_key=True)
    college_code = db.Column(db.String(20), unique=True, nullable=False)
    college_name = db.Column(db.String(100), nullable=False)

    majors = db.relationship("Major", back_populates="college")
    teachers = db.relationship("Teacher", back_populates="college")


class Major(TimestampMixin, db.Model):
    __tablename__ = "majors"

    major_id = db.Column(db.Integer, primary_key=True)
    major_code = db.Column(db.String(20), unique=True, nullable=False)
    major_name = db.Column(db.String(100), nullable=False)
    college_id = db.Column(db.Integer, db.ForeignKey("colleges.college_id"), nullable=True)

    college = db.relationship("College", back_populates="majors")
    classes = db.relationship("Class", back_populates="major")
    students = db.relationship("Student", back_populates="major")


class GradeYear(TimestampMixin, db.Model):
    __tablename__ = "grade_years"

    grade_year_id = db.Column(db.Integer, primary_key=True)
    year_code = db.Column(db.String(10), unique=True, nullable=False)
    year_name = db.Column(db.String(30), nullable=False)

    classes = db.relationship("Class", back_populates="grade_year")
    students = db.relationship("Student", back_populates="grade_year")


class Class(TimestampMixin, db.Model):
    __tablename__ = "classes"

    class_id = db.Column(db.Integer, primary_key=True)
    class_code = db.Column(db.String(30), unique=True, nullable=False)
    class_name = db.Column(db.String(100), nullable=False)
    major_id = db.Column(db.Integer, db.ForeignKey("majors.major_id"), nullable=False)
    grade_year_id = db.Column(
        db.Integer, db.ForeignKey("grade_years.grade_year_id"), nullable=False
    )

    major = db.relationship("Major", back_populates="classes")
    grade_year = db.relationship("GradeYear", back_populates="classes")
    students = db.relationship("Student", back_populates="class_")
    teaching_assignments = db.relationship("TeachingAssignment", back_populates="class_")


class Student(TimestampMixin, db.Model):
    __tablename__ = "students"

    student_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), unique=True, nullable=False)
    student_no = db.Column(db.String(30), unique=True, nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    major_id = db.Column(db.Integer, db.ForeignKey("majors.major_id"), nullable=False)
    grade_year_id = db.Column(
        db.Integer, db.ForeignKey("grade_years.grade_year_id"), nullable=False
    )
    class_id = db.Column(db.Integer, db.ForeignKey("classes.class_id"), nullable=False)

    user = db.relationship("User", back_populates="student")
    major = db.relationship("Major", back_populates="students")
    grade_year = db.relationship("GradeYear", back_populates="students")
    class_ = db.relationship("Class", back_populates="students")
    enrollments = db.relationship("Enrollment", back_populates="student")
    grades = db.relationship("Grade", back_populates="student")


class Teacher(TimestampMixin, db.Model):
    __tablename__ = "teachers"

    teacher_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), unique=True, nullable=False)
    teacher_no = db.Column(db.String(30), unique=True, nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    title = db.Column(db.String(80))
    college_id = db.Column(db.Integer, db.ForeignKey("colleges.college_id"), nullable=True)

    user = db.relationship("User", back_populates="teacher")
    college = db.relationship("College", back_populates="teachers")
    teaching_assignments = db.relationship("TeachingAssignment", back_populates="teacher")


class Admin(TimestampMixin, db.Model):
    __tablename__ = "admins"

    admin_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), unique=True, nullable=False)
    admin_no = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(80), nullable=False)

    user = db.relationship("User", back_populates="admin")


class Course(TimestampMixin, db.Model):
    __tablename__ = "courses"

    course_id = db.Column(db.Integer, primary_key=True)
    course_code = db.Column(db.String(30), unique=True, nullable=False, index=True)
    course_name = db.Column(db.String(120), nullable=False)
    credit = db.Column(db.Numeric(4, 1), default=0, nullable=False)
    grade_mode = db.Column(db.String(20), default="percentage", nullable=False)

    templates = db.relationship("CourseGradeTemplate", back_populates="course")
    teaching_assignments = db.relationship("TeachingAssignment", back_populates="course")
    enrollments = db.relationship("Enrollment", back_populates="course")


class GradePointRule(TimestampMixin, db.Model):
    __tablename__ = "grade_point_rules"

    rule_id = db.Column(db.Integer, primary_key=True)
    rule_type = db.Column(db.String(20), nullable=False)
    label = db.Column(db.String(50), nullable=False)
    min_score = db.Column(db.Integer)
    max_score = db.Column(db.Integer)
    grade_point = db.Column(db.Numeric(3, 1), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("rule_type", "label", name="uq_grade_point_rule_type_label"),
        db.CheckConstraint(
            "rule_type in ('percentage', 'level')", name="ck_grade_point_rules_type"
        ),
    )


class Semester(TimestampMixin, db.Model):
    __tablename__ = "semesters"

    semester_id = db.Column(db.Integer, primary_key=True)
    semester_code = db.Column(db.String(30), unique=True, nullable=False)
    semester_name = db.Column(db.String(80), nullable=False)
    is_current = db.Column(db.Boolean, default=False, nullable=False)

    teaching_assignments = db.relationship("TeachingAssignment", back_populates="semester")
    enrollments = db.relationship("Enrollment", back_populates="semester")


class CourseGradeTemplate(TimestampMixin, db.Model):
    __tablename__ = "course_grade_templates"

    template_id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=False)
    regular_weight = db.Column(db.Integer, default=0, nullable=False)
    experiment_weight = db.Column(db.Integer, default=0, nullable=False)
    midterm_weight = db.Column(db.Integer, default=0, nullable=False)
    final_weight = db.Column(db.Integer, default=0, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    course = db.relationship("Course", back_populates="templates")

    __table_args__ = (
        db.CheckConstraint(
            "regular_weight + experiment_weight + midterm_weight + final_weight = 100",
            name="ck_course_grade_templates_weight_sum",
        ),
    )


class TeachingAssignment(TimestampMixin, db.Model):
    __tablename__ = "teaching_assignments"

    assignment_id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.teacher_id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey("classes.class_id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.semester_id"), nullable=False)

    teacher = db.relationship("Teacher", back_populates="teaching_assignments")
    course = db.relationship("Course", back_populates="teaching_assignments")
    class_ = db.relationship("Class", back_populates="teaching_assignments")
    semester = db.relationship("Semester", back_populates="teaching_assignments")
    grades = db.relationship("Grade", back_populates="assignment")

    __table_args__ = (
        db.UniqueConstraint(
            "teacher_id",
            "course_id",
            "class_id",
            "semester_id",
            name="uq_teaching_assignment_scope",
        ),
    )


class Enrollment(TimestampMixin, db.Model):
    __tablename__ = "enrollments"

    enrollment_id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=False)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.semester_id"), nullable=False)

    student = db.relationship("Student", back_populates="enrollments")
    course = db.relationship("Course", back_populates="enrollments")
    semester = db.relationship("Semester", back_populates="enrollments")

    __table_args__ = (
        db.UniqueConstraint("student_id", "course_id", "semester_id", name="uq_enrollment_scope"),
    )


class Grade(TimestampMixin, db.Model):
    __tablename__ = "grades"

    grade_id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    assignment_id = db.Column(
        db.Integer, db.ForeignKey("teaching_assignments.assignment_id"), nullable=False
    )
    regular_score = db.Column(db.Integer)
    experiment_score = db.Column(db.Integer)
    midterm_score = db.Column(db.Integer)
    final_score = db.Column(db.Integer)
    total_score = db.Column(db.Integer)
    grade_point = db.Column(db.Numeric(3, 1))
    grade_status = db.Column(db.String(30), default="draft", nullable=False)
    published_at = db.Column(db.DateTime)
    pending_regular_score = db.Column(db.Integer)
    pending_experiment_score = db.Column(db.Integer)
    pending_midterm_score = db.Column(db.Integer)
    pending_final_score = db.Column(db.Integer)
    pending_total_score = db.Column(db.Integer)
    pending_grade_point = db.Column(db.Numeric(3, 1))
    pending_modify_reason = db.Column(db.String(300))
    modify_count = db.Column(db.Integer, default=0, nullable=False)
    last_modified_at = db.Column(db.DateTime)

    student = db.relationship("Student", back_populates="grades")
    assignment = db.relationship("TeachingAssignment", back_populates="grades")
    knowledge_errors = db.relationship("KnowledgeErrorRecord", back_populates="grade")
    recheck_requests = db.relationship("RecheckRequest", back_populates="grade")
    modify_requests = db.relationship("GradeModifyRequest", back_populates="grade")

    __table_args__ = (
        db.UniqueConstraint("student_id", "assignment_id", name="uq_grade_student_assignment"),
    )


class KnowledgeErrorRecord(TimestampMixin, db.Model):
    __tablename__ = "knowledge_error_records"

    record_id = db.Column(db.Integer, primary_key=True)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.grade_id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=False)
    exam_name = db.Column(db.String(80))
    exam_date = db.Column(db.Date)
    knowledge_point = db.Column(db.String(150), nullable=False)
    error_count = db.Column(db.Integer, default=0, nullable=False)

    grade = db.relationship("Grade", back_populates="knowledge_errors")


class PublishEvent(TimestampMixin, db.Model):
    __tablename__ = "publish_events"

    publish_event_id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(
        db.Integer, db.ForeignKey("teaching_assignments.assignment_id"), nullable=False
    )
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.teacher_id"), nullable=False)
    event_type = db.Column(db.String(30), nullable=False)
    published_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class DashboardSnapshot(TimestampMixin, db.Model):
    __tablename__ = "dashboard_snapshots"

    snapshot_id = db.Column(db.Integer, primary_key=True)
    snapshot_type = db.Column(db.String(40), nullable=False, index=True)
    publish_event_id = db.Column(
        db.Integer, db.ForeignKey("publish_events.publish_event_id"), nullable=True
    )
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.teacher_id"), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey("classes.class_id"), nullable=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.semester_id"), nullable=True)
    average_score = db.Column(db.Numeric(5, 2))
    highest_score = db.Column(db.Integer)
    lowest_score = db.Column(db.Integer)
    pass_rate = db.Column(db.Numeric(5, 2))
    excellent_rate = db.Column(db.Numeric(5, 2))
    chart_data = db.Column(db.JSON)


class AIReport(TimestampMixin, db.Model):
    __tablename__ = "ai_reports"

    report_id = db.Column(db.Integer, primary_key=True)
    owner_role = db.Column(db.String(20), nullable=False)
    report_type = db.Column(db.String(40), nullable=False)
    publish_event_id = db.Column(
        db.Integer, db.ForeignKey("publish_events.publish_event_id"), nullable=True
    )
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.teacher_id"), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey("classes.class_id"), nullable=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.semester_id"), nullable=True)
    report_content = db.Column(db.Text)
    generate_status = db.Column(db.String(30), default="not_generated", nullable=False)
    generated_at = db.Column(db.DateTime)


class RecheckRequest(TimestampMixin, db.Model):
    __tablename__ = "recheck_requests"

    recheck_id = db.Column(db.Integer, primary_key=True)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.grade_id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("students.student_id"), nullable=False)
    requested_items = db.Column(db.JSON, nullable=False)
    reason = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(30), default="pending", nullable=False)
    teacher_result = db.Column(db.String(50))
    teacher_comment = db.Column(db.String(300))
    handled_at = db.Column(db.DateTime)

    grade = db.relationship("Grade", back_populates="recheck_requests")


class GradeModifyRequest(TimestampMixin, db.Model):
    __tablename__ = "grade_modify_requests"

    modify_request_id = db.Column(db.Integer, primary_key=True)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.grade_id"), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.teacher_id"), nullable=False)
    reason = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(30), default="pending", nullable=False)
    requested_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    approved_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.admin_id"))
    approved_at = db.Column(db.DateTime)
    temporary_permission_expires_at = db.Column(db.DateTime)
    used_at = db.Column(db.DateTime)

    grade = db.relationship("Grade", back_populates="modify_requests")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    audit_log_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), nullable=True)
    username = db.Column(db.String(64))
    role = db.Column(db.String(20))
    operation_type = db.Column(db.String(50), nullable=False, index=True)
    object_type = db.Column(db.String(50))
    object_id = db.Column(db.String(64))
    result = db.Column(db.String(20), nullable=False)
    message = db.Column(db.String(255))
    ip_address = db.Column(db.String(64))
    old_value = db.Column(db.JSON)
    new_value = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class AICallLog(db.Model):
    __tablename__ = "ai_call_logs"

    ai_call_log_id = db.Column(db.Integer, primary_key=True)
    call_type = db.Column(db.String(50), nullable=False)
    report_type = db.Column(db.String(50))
    status = db.Column(db.String(30), nullable=False)
    failure_reason = db.Column(db.String(255))
    course_id = db.Column(db.Integer, db.ForeignKey("courses.course_id"), nullable=True)
    class_size = db.Column(db.Integer)
    field_count = db.Column(db.Integer)
    retry_count = db.Column(db.Integer, default=0, nullable=False)
    task_id = db.Column(db.String(80), index=True)
    called_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
