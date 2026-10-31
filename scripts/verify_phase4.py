import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import (
    AICallLog,
    AIReport,
    Class,
    Course,
    CourseGradeTemplate,
    DashboardSnapshot,
    Enrollment,
    Grade,
    GradeYear,
    KnowledgeErrorRecord,
    Major,
    PublishEvent,
    Semester,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.seed import seed_demo_data
from app.services.grade_service import publish_grades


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


def seed_phase4_data():
    major = Major(major_code="P4", major_name="Phase4 Major")
    year = GradeYear(year_code="26", year_name="Grade 2026")
    db.session.add_all([major, year])
    db.session.flush()

    class_ = Class(
        class_code="0926011",
        class_name="Phase4 Class",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
    )
    course = Course(course_code="C940", course_name="Phase4 Course", credit=3, grade_mode="percentage")
    semester = Semester(semester_code="2026-P4", semester_name="Phase4 Semester", is_current=True)
    db.session.add_all([class_, course, semester])
    db.session.flush()

    teacher_user = make_user("T940", "teacher")
    other_teacher_user = make_user("T941", "teacher")
    student_user = make_user("092601101", "student")
    other_student_user = make_user("092601102", "student")
    db.session.flush()

    teacher = Teacher(user_id=teacher_user.user_id, teacher_no="T940", name="Phase4 Teacher")
    other_teacher = Teacher(user_id=other_teacher_user.user_id, teacher_no="T941", name="Other Phase4 Teacher")
    student = Student(
        user_id=student_user.user_id,
        student_no="092601101",
        name="Phase4 Student",
        major_id=major.major_id,
        grade_year_id=year.grade_year_id,
        class_id=class_.class_id,
    )
    other_student = Student(
        user_id=other_student_user.user_id,
        student_no="092601102",
        name="Other Phase4 Student",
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

    db.session.add_all(
        [
            Enrollment(student_id=student.student_id, course_id=course.course_id, semester_id=semester.semester_id),
            Enrollment(student_id=other_student.student_id, course_id=course.course_id, semester_id=semester.semester_id),
        ]
    )
    db.session.commit()
    return assignment, student, other_student


def save_scores(client, assignment, student, other_student):
    return client.post(
        f"/teacher/assignments/{assignment.assignment_id}/grades/save",
        data={
            f"regular_score_{student.student_id}": "58",
            f"midterm_score_{student.student_id}": "55",
            f"final_score_{student.student_id}": "60",
            f"regular_score_{other_student.student_id}": "90",
            f"midterm_score_{other_student.student_id}": "92",
            f"final_score_{other_student.student_id}": "94",
        },
    )


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        assignment, student, other_student = seed_phase4_data()
        client = app.test_client()

        assert_true(login(client, "T940").headers["Location"].endswith("/teacher/home"), "teacher login")
        assert_true(save_scores(client, assignment, student, other_student).status_code == 302, "save phase4 scores")
        snapshot_baseline = DashboardSnapshot.query.count()
        report_baseline = AIReport.query.count()
        log_baseline = AICallLog.query.count()
        assert_true(client.post(f"/teacher/assignments/{assignment.assignment_id}/grades/publish").status_code == 302, "publish phase4 scores")

        assert_true(PublishEvent.query.filter_by(assignment_id=assignment.assignment_id).count() == 1, "publish event created")
        assert_true(DashboardSnapshot.query.count() >= snapshot_baseline + 5, "snapshots created")
        report_types = {row.report_type for row in AIReport.query.all()}
        assert_true({"teacher_class", "student_overall"}.issubset(report_types), "publish creates class and overall reports")
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=student.student_id,
                course_id=assignment.course_id,
            ).count() == 0,
            "student course report waits for exam upload",
        )
        assert_true(AICallLog.query.count() >= log_baseline + 3, "ai call logs")

        grade = Grade.query.filter_by(student_id=student.student_id, assignment_id=assignment.assignment_id).one()
        db.session.add(
            KnowledgeErrorRecord(
                grade_id=grade.grade_id,
                student_id=student.student_id,
                course_id=assignment.course_id,
                exam_name="期末",
                knowledge_point="函数极限",
                error_count=3,
            )
        )
        db.session.add(
            AIReport(
                owner_role="student",
                report_type="student_exam",
                student_id=student.student_id,
                class_id=assignment.class_id,
                course_id=assignment.course_id,
                semester_id=assignment.semester_id,
                report_content="请重点复习函数极限，并结合错题重新推导关键步骤。",
                generate_status="success",
            )
        )
        db.session.commit()
        before_republish_snapshots = DashboardSnapshot.query.count()
        publish_grades(assignment, assignment.teacher, allow_republish=True)
        assert_true(DashboardSnapshot.query.count() > before_republish_snapshots, "republish creates latest snapshot")
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=student.student_id,
                course_id=assignment.course_id,
                generate_status="success",
            ).count() == 1,
            "uploaded exam analysis keeps the target student course report",
        )
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=other_student.student_id,
                course_id=assignment.course_id,
            ).count() == 0,
            "one student's knowledge data does not create another student's report",
        )

        teacher_dashboard = client.get(f"/teacher/assignments/{assignment.assignment_id}/dashboard").get_data(as_text=True)
        assert_true("分数分布" in teacher_dashboard, "teacher dashboard distribution")
        assert_true("AI 教学建议" in teacher_dashboard, "teacher dashboard ai")
        assert_true("函数极限" in teacher_dashboard, "teacher knowledge data")
        assert_true("Phase4 Student" not in teacher_dashboard, "teacher dashboard keeps details off main page")
        assert_true("Phase4 Student" in client.get(f"/teacher/assignments/{assignment.assignment_id}/students").get_data(as_text=True), "teacher detail page")
        client.post("/logout")

        login(client, "T941")
        assert_true(client.get(f"/teacher/assignments/{assignment.assignment_id}/dashboard").status_code == 302, "other teacher denied dashboard")
        client.post("/logout")

        login(client, "092601101")
        student_home = client.get("/student/home").get_data(as_text=True)
        assert_true("学业档案首页" in student_home and "课程 GPA 雷达" in student_home, "student home dashboard")
        student_dashboard = client.get("/student/dashboard").get_data(as_text=True)
        assert_true("低绩点提示" in student_dashboard and "Phase4 Course" in student_dashboard, "student low gpa hint")
        detail = client.get(f"/student/grades/{grade.grade_id}").get_data(as_text=True)
        assert_true("单科 AI 建议" in detail and "函数极限" in detail, "student detail ai and knowledge")
        client.post("/logout")

        login(client, "092601102")
        assert_true(client.get(f"/student/grades/{grade.grade_id}").status_code == 302, "student denied other grade")
        client.post("/logout")

        login(client, "admin001")
        ai_status = client.get("/admin/ai-status").get_data(as_text=True)
        assert_true("匿名任务号" in ai_status and "综合建议" not in ai_status, "admin sees status only")
        client.post("/logout")

        os.environ["MOCK_AI_FORCE_FAIL"] = "1"
        login(client, "T940")
        client.post(f"/teacher/assignments/{assignment.assignment_id}/grades/publish")
        os.environ.pop("MOCK_AI_FORCE_FAIL", None)
        assert_true(AIReport.query.filter_by(generate_status="failed").count() >= 1, "mock ai failure stored")
        assert_true(Grade.query.filter_by(assignment_id=assignment.assignment_id, grade_status="published_open").count() == 2, "ai failure does not block grades")
        client.post("/logout")

        log_text = " ".join(
            " ".join(
                str(value or "")
                for value in [
                    log.call_type,
                    log.report_type,
                    log.status,
                    log.failure_reason,
                    log.task_id,
                ]
            )
            for log in AICallLog.query.all()
        )
        assert_true("Phase4 Student" not in log_text and "092601101" not in log_text and "综合建议" not in log_text, "ai logs are desensitized")

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase4 verification passed")


if __name__ == "__main__":
    main()
