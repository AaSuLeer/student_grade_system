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
    GradePointRule,
    GradeYear,
    Major,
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


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        client = app.test_client()

        assert_true(login(client, "admin001").headers["Location"].endswith("/admin/home"), "admin login")
        for path in ["/admin/home", "/admin/users", "/admin/data", "/admin/teaching"]:
            assert_true(client.get(path).status_code == 200, f"admin can access {path}")

        client.post(
            "/admin/data/majors",
            data={"major_code": "P2", "major_name": "Phase2 Major"},
        )
        client.post(
            "/admin/data/grade-years",
            data={"year_code": "24", "year_name": "Grade 2024"},
        )
        assert_true(Major.query.filter_by(major_code="P2").one(), "major created")
        assert_true(GradeYear.query.filter_by(year_code="24").one(), "grade year created")

        phase2_major = Major.query.filter_by(major_code="P2").one()
        phase2_year = GradeYear.query.filter_by(year_code="24").one()
        client.post(
            "/admin/data/classes",
            data={
                "class_code": "0924011",
                "class_name": "Phase2 Class",
                "major_id": phase2_major.major_id,
                "grade_year_id": phase2_year.grade_year_id,
            },
        )
        assert_true(Class.query.filter_by(class_code="0924011").one(), "class created")

        class_ = Class.query.filter_by(class_code="0923011").one()
        major = Major.query.filter_by(major_code="01").one()
        grade_year = GradeYear.query.filter_by(year_code="23").one()

        client.post(
            "/admin/data/courses",
            data={
                "course_code": "C900",
                "course_name": "Phase2 Course",
                "credit": "3.0",
                "grade_mode": "percentage",
            },
        )
        client.post(
            "/admin/data/semesters",
            data={
                "semester_code": "2026-SP",
                "semester_name": "Spring 2026",
                "is_current": "y",
            },
        )
        client.post(
            "/admin/data/students",
            data={
                "name": "Phase2 Student",
                "class_id": class_.class_id,
                "major_id": major.major_id,
                "grade_year_id": grade_year.grade_year_id,
                "sequence": "31",
            },
        )
        client.post(
            "/admin/data/teachers",
            data={"teacher_no": "T900", "name": "Phase2 Teacher", "title": "Lecturer"},
        )
        client.post(
            "/admin/data/grade-point-rules",
            data={
                "rule_type": "percentage",
                "label": "90-100",
                "min_score": "90",
                "max_score": "100",
                "grade_point": "5.0",
            },
        )

        assert_true(User.query.filter_by(username="092301131").one(), "generated student account")
        assert_true(Student.query.filter_by(student_no="092301131").one(), "generated student record")
        assert_true(User.query.filter_by(username="T900").one(), "teacher account")
        assert_true(Course.query.filter_by(course_code="C900").one(), "course created")
        assert_true(GradePointRule.query.filter_by(label="90-100").one(), "grade point rule created")

        course = Course.query.filter_by(course_code="C900").one()
        semester = Semester.query.filter_by(semester_code="2026-SP").one()
        teacher = Teacher.query.filter_by(teacher_no="T900").one()
        student = Student.query.filter_by(student_no="092301131").one()

        bad_template = client.post(
            "/admin/teaching/templates",
            data={
                "course_id": course.course_id,
                "regular_weight": "10",
                "experiment_weight": "10",
                "midterm_weight": "10",
                "final_weight": "10",
            },
        )
        assert_true(bad_template.status_code == 302, "bad template request returns")
        assert_true(
            CourseGradeTemplate.query.filter_by(course_id=course.course_id).count() == 0,
            "bad weight rejected",
        )

        client.post(
            "/admin/teaching/templates",
            data={
                "course_id": course.course_id,
                "regular_weight": "20",
                "experiment_weight": "0",
                "midterm_weight": "30",
                "final_weight": "50",
            },
        )
        assert_true(CourseGradeTemplate.query.filter_by(course_id=course.course_id).one(), "template created")

        client.post(
            "/admin/teaching/assignments",
            data={
                "teacher_id": teacher.teacher_id,
                "course_id": course.course_id,
                "class_id": class_.class_id,
                "semester_id": semester.semester_id,
            },
        )
        assert_true(
            TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id).one(),
            "assignment created",
        )
        client.post(
            "/admin/teaching/enrollments",
            data={
                "student_id": student.student_id,
                "course_id": course.course_id,
                "semester_id": semester.semester_id,
            },
        )
        assert_true(Enrollment.query.filter_by(student_id=student.student_id).first(), "enrollment created")

        duplicate_assignments_before = TeachingAssignment.query.count()
        client.post(
            "/admin/teaching/assignments",
            data={
                "teacher_id": teacher.teacher_id,
                "course_id": course.course_id,
                "class_id": class_.class_id,
                "semester_id": semester.semester_id,
            },
        )
        assert_true(
            TeachingAssignment.query.count() == duplicate_assignments_before,
            "duplicate assignment rejected",
        )

        t_user = User.query.filter_by(username="T900").one()
        client.post(f"/admin/users/{t_user.user_id}/disable")
        client.post("/logout")
        assert_true(login(client, "T900").status_code == 403, "disabled teacher denied")
        login(client, "admin001")
        client.post(f"/admin/users/{t_user.user_id}/enable")
        client.post(f"/admin/users/{t_user.user_id}/reset-password")
        assert_true(t_user.password_hash != "000000", "reset password hashed")
        client.post("/logout")
        assert_true(login(client, "T900").headers["Location"].endswith("/teacher/home"), "teacher reset login")
        assert_true(">1<" in client.get("/teacher/home").get_data(as_text=True), "teacher count page")
        client.post("/logout")

        login(client, "092301131")
        assert_true(client.get("/admin/data").status_code == 403, "student denied admin data")
        client.post("/logout")

        operations = {row.operation_type for row in AuditLog.query.all()}
        expected = {
            "admin_create_student",
            "admin_create_teacher",
            "admin_create_course",
            "admin_create_grade_template",
            "admin_create_teaching_assignment",
            "admin_create_enrollment",
            "admin_disable_user",
            "admin_reset_password",
        }
        assert_true(expected.issubset(operations), "admin audit logs")

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase2 verification passed")


if __name__ == "__main__":
    main()
