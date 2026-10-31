import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Class,
    Course,
    CourseGradeTemplate,
    Enrollment,
    Grade,
    GradeYear,
    Major,
    PublishEvent,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.seed import seed_demo_data


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def make_user(username, role):
    user = User(username=username, role=role, is_active_account=True)
    user.set_password("000000")
    db.session.add(user)
    db.session.flush()
    return user


def seed_phase3_data():
    major = Major(major_code="P3", major_name="Phase3 Major")
    year = GradeYear(year_code="25", year_name="Grade 2025")
    db.session.add_all([major, year])
    db.session.flush()

    class_ = Class(
        class_code="0925011",
        class_name="Phase3 Class",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
    )
    course = Course(
        course_code="C930",
        course_name="Phase3 Course",
        credit=3,
        grade_mode="percentage",
    )
    semester = Semester(
        semester_code="2026-P3",
        semester_name="Phase3 Semester",
        is_current=True,
    )
    db.session.add_all([class_, course, semester])
    db.session.flush()

    teacher_user = make_user("T930", "teacher")
    other_teacher_user = make_user("T931", "teacher")
    student_user = make_user("092501101", "student")
    other_student_user = make_user("092501102", "student")
    db.session.flush()

    teacher = Teacher(user_id=teacher_user.user_id, teacher_no="T930", name="Phase3 Teacher")
    other_teacher = Teacher(
        user_id=other_teacher_user.user_id,
        teacher_no="T931",
        name="Other Teacher",
    )
    student = Student(
        user_id=student_user.user_id,
        student_no="092501101",
        name="Phase3 Student",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
        class_id=class_.class_id,
    )
    other_student = Student(
        user_id=other_student_user.user_id,
        student_no="092501102",
        name="Other Student",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
        class_id=class_.class_id,
    )
    db.session.add_all([teacher, other_teacher, student, other_student])
    db.session.flush()

    template = CourseGradeTemplate(
        course_id=course.course_id,
        regular_weight=20,
        experiment_weight=0,
        midterm_weight=30,
        final_weight=50,
    )
    assignment = TeachingAssignment(
        teacher_id=teacher.teacher_id,
        course_id=course.course_id,
        class_id=class_.class_id,
        semester_id=semester.semester_id,
    )
    db.session.add_all([template, assignment])
    db.session.flush()

    enrollment = Enrollment(
        student_id=student.student_id,
        course_id=course.course_id,
        semester_id=semester.semester_id,
    )
    other_enrollment = Enrollment(
        student_id=other_student.student_id,
        course_id=course.course_id,
        semester_id=semester.semester_id,
    )
    db.session.add_all([enrollment, other_enrollment])
    db.session.commit()
    return assignment, student, other_student


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        assignment, student, other_student = seed_phase3_data()
        client = app.test_client()

        assert_true(login(client, "T930").headers["Location"].endswith("/teacher/home"), "teacher login")
        assignments_page = client.get("/teacher/assignments").get_data(as_text=True)
        assert_true("Phase3 Course" in assignments_page, "teacher sees own assignment")

        client.post("/logout")
        login(client, "T931")
        other_page = client.get("/teacher/assignments").get_data(as_text=True)
        assert_true("Phase3 Course" not in other_page, "other teacher cannot see assignment")
        assert_true(
            client.get(f"/teacher/assignments/{assignment.assignment_id}/grades").status_code == 302,
            "other teacher denied grade entry",
        )
        client.post("/logout")

        login(client, "T930")
        grade_page = client.get(f"/teacher/assignments/{assignment.assignment_id}/grades").get_data(
            as_text=True
        )
        assert_true("092501101" in grade_page, "teacher sees enrolled student")

        save_response = client.post(
            f"/teacher/assignments/{assignment.assignment_id}/grades/save",
            data={
                f"regular_score_{student.student_id}": "89.5",
                f"midterm_score_{student.student_id}": "80",
                f"final_score_{student.student_id}": "90",
                f"regular_score_{other_student.student_id}": "70",
                f"midterm_score_{other_student.student_id}": "75",
                f"final_score_{other_student.student_id}": "79",
            },
        )
        assert_true(save_response.status_code == 302, "save draft redirects")
        grade = Grade.query.filter_by(
            assignment_id=assignment.assignment_id,
            student_id=student.student_id,
        ).one()
        assert_true(grade.regular_score == 90, "round half up")
        assert_true(grade.experiment_score is None, "zero weight omitted")
        assert_true(grade.total_score == 87, "total calculated")
        assert_true(str(grade.grade_point) == "3.7", "grade point calculated")
        assert_true(Grade.query.filter_by(assignment_id=assignment.assignment_id).count() == 2, "drafts created")

        client.post("/logout")
        login(client, "092501101")
        student_grades_page = client.get("/student/grades").get_data(as_text=True)
        assert_true("成绩未发布" in student_grades_page, "draft hidden from student")
        assert_true("87" not in student_grades_page, "draft score not visible")
        client.post("/logout")

        login(client, "T930")
        publish_response = client.post(
            f"/teacher/assignments/{assignment.assignment_id}/grades/publish"
        )
        assert_true(publish_response.status_code == 302, "publish redirects")
        grade = db.session.get(Grade, grade.grade_id)
        assert_true(grade.grade_status == "published_open", "published status")
        assert_true(PublishEvent.query.filter_by(assignment_id=assignment.assignment_id).count() == 1, "publish event")
        assert_true(
            AuditLog.query.filter_by(operation_type="teacher_publish_grades").count() == 1,
            "publish audit",
        )
        client.post("/logout")

        login(client, "092501101")
        student_grades_page = client.get("/student/grades").get_data(as_text=True)
        assert_true("87" in student_grades_page, "published score visible")
        detail_page = client.get(f"/student/grades/{grade.grade_id}").get_data(as_text=True)
        assert_true("Phase3 Course" in detail_page, "detail visible")
        assert_true("成绩构成" in detail_page, "composition chart")
        client.post("/logout")

        login(client, "092501102")
        assert_true(
            client.get(f"/student/grades/{grade.grade_id}").status_code == 302,
            "student cannot view other student's grade",
        )

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase3 verification passed")


if __name__ == "__main__":
    main()
