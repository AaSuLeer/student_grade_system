from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.models import Student
from app.services.grade_service import (
    GradeServiceError,
    get_student_published_grade,
    student_course_rows,
)
from app.services.snapshot_service import (
    student_dashboard_context,
    student_grade_detail_context,
    student_home_context,
)
from app.services.review_service import (
    ReviewServiceError,
    recheck_form_context,
    recheck_state,
    student_recheck_rows,
    submit_recheck,
)
from app.utils.decorators import student_required


student_bp = Blueprint("student", __name__, url_prefix="/student")


def _current_student():
    return Student.query.filter_by(user_id=current_user.user_id).first()


@student_bp.route("/home")
@student_required
def home():
    student = _current_student()
    context = student_home_context(student) if student else {"student": None, "data": {}}
    return render_template("student/home.html", **context)


@student_bp.route("/dashboard")
@student_required
def dashboard():
    student = _current_student()
    context = student_dashboard_context(student) if student else {"student": None, "data": {}, "report": None}
    return render_template("student/dashboard.html", **context)


@student_bp.route("/grades")
@student_required
def grades():
    student = _current_student()
    rows = student_course_rows(student) if student else []
    return render_template("student/grades.html", rows=rows, student=student)


@student_bp.route("/grades/<int:grade_id>")
@student_required
def grade_detail(grade_id):
    student = _current_student()
    try:
        grade, template = get_student_published_grade(grade_id, student)
    except GradeServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("student.grades"))
    context = student_grade_detail_context(grade, template)
    context["recheck_state"] = recheck_state(grade, student)
    return render_template("student/grade_detail.html", grade=grade, template=template, **context)


@student_bp.route("/grades/<int:grade_id>/recheck", methods=["GET", "POST"])
@student_required
def recheck_grade(grade_id):
    student = _current_student()
    try:
        grade, _template = get_student_published_grade(grade_id, student)
        context = recheck_form_context(grade, student)
        if request.method == "POST":
            submit_recheck(grade, student, request.form)
            flash("复核申请已提交。", "success")
            return redirect(url_for("student.rechecks"))
    except (GradeServiceError, ReviewServiceError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("student.grade_detail", grade_id=grade_id))
    return render_template("student/recheck_form.html", **context)


@student_bp.route("/rechecks")
@student_required
def rechecks():
    student = _current_student()
    rows = student_recheck_rows(student) if student else []
    return render_template("student/rechecks.html", rows=rows)
