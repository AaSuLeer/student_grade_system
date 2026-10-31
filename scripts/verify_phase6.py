import sys
from io import BytesIO
from pathlib import Path

import fitz
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    AIReport,
    Class,
    Course,
    Enrollment,
    Grade,
    GradeModifyRequest,
    KnowledgeErrorRecord,
    Student,
    Teacher,
    TeachingAssignment,
    User,
)
from app.services.seed import seed_demo_data
from app.services.grade_service import assignment_students
from app.services.exam_analysis_service import ExamAnalysisError, upload_student_exam
import app.services.exam_analysis_service as exam_analysis_service


SAMPLE_DOCX = ROOT.parent / "试卷" / "信息系统分析与设计期末考试.docx"


def valid_pdf_bytes():
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Student exam")
    data = document.tobytes()
    document.close()
    return data


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def login(client, username, password="000000"):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=False)


def workbook_file(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        client = app.test_client()

        assert_true(Student.query.count() >= 30, "30 students seeded")
        assert_true(Teacher.query.count() >= 5, "5 teachers seeded")
        assert_true(Course.query.count() >= 8, "8 courses seeded")
        assert_true(Course.query.filter_by(grade_mode="level").count() >= 2, "two level courses")
        assert_true(GradeModifyRequest.query.count() >= 1, "modify request demo")

        login(client, "T001")
        assignment = TeachingAssignment.query.filter_by(teacher_id=Teacher.query.filter_by(teacher_no="T001").one().teacher_id).first()
        template_resp = client.get(f"/teacher/assignments/{assignment.assignment_id}/grades/import-template")
        assert_true(template_resp.status_code == 200 and template_resp.data[:2] == b"PK", "teacher downloads template")

        draft_assignment = TeachingAssignment.query.filter(TeachingAssignment.assignment_id != assignment.assignment_id).first()
        if draft_assignment.teacher.teacher_no != "T001":
            client.post("/logout")
            login(client, draft_assignment.teacher.teacher_no)
        students = Student.query.filter_by(class_id=draft_assignment.class_id).limit(2).all()
        headers = ["学号", "姓名", "平时成绩(20%)", "期中成绩(30%)", "期末成绩(50%)"]
        valid = workbook_file(headers, [[students[0].student_no, students[0].name, 80, 81, 82], [students[1].student_no, students[1].name, 83, 84, 85]])
        import_resp = client.post(
            f"/teacher/assignments/{draft_assignment.assignment_id}/grades/import",
            data={"mode": "overwrite", "grade_file": (valid, "grades.xlsx")},
            content_type="multipart/form-data",
        )
        assert_true(import_resp.status_code == 302, "valid import redirects")
        assert_true(Grade.query.filter_by(assignment_id=draft_assignment.assignment_id).count() >= 2, "valid import creates drafts")

        invalid = workbook_file(headers, [[students[0].student_no, students[0].name, 999, 81, 82]])
        invalid_resp = client.post(
            f"/teacher/assignments/{draft_assignment.assignment_id}/grades/import",
            data={"mode": "overwrite", "grade_file": (invalid, "bad.xlsx")},
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        assert_true("import-errors" in invalid_resp.headers["Location"], "invalid import returns error report link")
        error_resp = client.get(invalid_resp.headers["Location"])
        assert_true(error_resp.status_code == 200 and error_resp.data[:2] == b"PK", "download grade error report")
        report_wb = load_workbook(BytesIO(error_resp.data))
        assert_true(report_wb.active["A1"].value == "行号" and report_wb.active["D1"].value == "原因", "error report fields")

        client.post("/logout")
        login(client, "T001")
        export_resp = client.get(f"/teacher/assignments/{assignment.assignment_id}/grades/export")
        assert_true(export_resp.status_code == 200 and export_resp.data[:2] == b"PK", "teacher exports grades")
        assert_true(AuditLog.query.filter_by(operation_type="teacher_export_grades").count() >= 1, "export audit")

        current_teacher = Teacher.query.filter_by(teacher_no="T001").one()
        other_assignment = TeachingAssignment.query.filter(TeachingAssignment.teacher_id != current_teacher.teacher_id).first()
        denied = client.get(f"/teacher/assignments/{other_assignment.assignment_id}/grades/export")
        assert_true(denied.status_code == 302, "teacher cannot export unrelated assignment")

        upload_assignment = assignment
        upload_students = assignment_students(upload_assignment)[:2]
        target_a, target_b = upload_students
        grade_a = Grade.query.filter_by(
            assignment_id=upload_assignment.assignment_id,
            student_id=target_a.student_id,
        ).first()
        if grade_a is None:
            grade_a = Grade(
                assignment_id=upload_assignment.assignment_id,
                student_id=target_a.student_id,
                grade_status="draft",
            )
            db.session.add(grade_a)
            db.session.commit()
        grade_b = Grade.query.filter_by(
            assignment_id=upload_assignment.assignment_id,
            student_id=target_b.student_id,
        ).first()
        if grade_b:
            KnowledgeErrorRecord.query.filter_by(grade_id=grade_b.grade_id).delete()
        AIReport.query.filter_by(
            report_type="student_exam",
            student_id=target_b.student_id,
            course_id=upload_assignment.course_id,
        ).delete()
        db.session.commit()
        page = client.get(
            f"/teacher/assignments/{upload_assignment.assignment_id}/knowledge-upload"
        ).get_data(as_text=True)
        assert_true(target_a.student_no in page and target_b.student_no in page, "exam page lists students")

        upload_resp = client.post(
            f"/teacher/assignments/{upload_assignment.assignment_id}/students/{target_a.student_id}/exam-upload",
            data={"exam_file": (BytesIO(valid_pdf_bytes()), "exam.pdf")},
            content_type="multipart/form-data",
        )
        assert_true(upload_resp.status_code == 302, "individual pdf upload")
        assert_true(
            KnowledgeErrorRecord.query.filter_by(student_id=target_a.student_id).count() == 2,
            "target student knowledge records stored",
        )
        assert_true(
            KnowledgeErrorRecord.query.filter_by(
                student_id=target_b.student_id,
                course_id=upload_assignment.course_id,
            ).count() == 0,
            "other student receives no copied records",
        )
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=target_a.student_id,
                course_id=upload_assignment.course_id,
            ).count() == 1,
            "target student receives course advice",
        )

        grade_b = Grade.query.filter_by(
            assignment_id=upload_assignment.assignment_id,
            student_id=target_b.student_id,
        ).first()
        if grade_b:
            KnowledgeErrorRecord.query.filter_by(grade_id=grade_b.grade_id).delete()
            db.session.delete(grade_b)
            db.session.commit()
        docx_resp = client.post(
            f"/teacher/assignments/{upload_assignment.assignment_id}/students/{target_b.student_id}/exam-upload",
            data={"exam_file": (BytesIO(SAMPLE_DOCX.read_bytes()), "exam.docx")},
            content_type="multipart/form-data",
        )
        assert_true(docx_resp.status_code == 302, "individual docx upload")
        grade_b = Grade.query.filter_by(
            assignment_id=upload_assignment.assignment_id,
            student_id=target_b.student_id,
        ).one()
        assert_true(
            grade_b.total_score is None and grade_b.grade_status == "draft",
            "upload without grade creates empty draft only",
        )
        assert_true(
            KnowledgeErrorRecord.query.filter_by(student_id=target_a.student_id).count() == 2,
            "second student upload does not overwrite first student",
        )

        class FailingAnalyzer:
            call_type = "exam_analysis_test"

            def analyze(self, *_args):
                raise RuntimeError("forced analysis failure")

        class Upload:
            filename = "failed.png"

            @staticmethod
            def read():
                return (ROOT / "app" / "static" / "img" / "avatar_student_first.png").read_bytes()

        try:
            upload_student_exam(
                upload_assignment,
                target_b,
                grade_b,
                Upload(),
                upload_assignment.teacher,
                analyzer=FailingAnalyzer(),
            )
            raise AssertionError("analysis failure should be reported")
        except ExamAnalysisError:
            pass
        assert_true(
            KnowledgeErrorRecord.query.filter_by(student_id=target_b.student_id).count() == 0,
            "failed analysis clears only target student",
        )
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=target_b.student_id,
                course_id=upload_assignment.course_id,
            ).count() == 0,
            "failed analysis leaves no student advice",
        )
        assert_true(
            KnowledgeErrorRecord.query.filter_by(student_id=target_a.student_id).count() == 2,
            "failed analysis does not affect another student",
        )

        original_regenerator = exam_analysis_service._regenerate_teacher_report

        def fail_regenerator(_assignment):
            raise RuntimeError("forced teacher report failure")

        exam_analysis_service._regenerate_teacher_report = fail_regenerator
        try:
            postprocess_resp = client.post(
                f"/teacher/assignments/{upload_assignment.assignment_id}/students/{target_a.student_id}/exam-upload",
                data={
                    "exam_file": (
                        BytesIO(
                            (ROOT / "app" / "static" / "img" / "avatar_student_first.png").read_bytes()
                        ),
                        "exam.png",
                    )
                },
                content_type="multipart/form-data",
            )
        finally:
            exam_analysis_service._regenerate_teacher_report = original_regenerator
        assert_true(postprocess_resp.status_code == 302, "teacher report failure does not return 500")
        assert_true(
            AIReport.query.filter_by(
                report_type="student_exam",
                student_id=target_a.student_id,
                course_id=upload_assignment.course_id,
                generate_status="success",
            ).count() == 1,
            "student analysis persists when teacher report update fails",
        )
        assert_true(
            AuditLog.query.filter_by(
                operation_type="generate_ai_report",
                result="failed",
                object_id=str(upload_assignment.assignment_id),
            ).count() >= 1,
            "teacher report postprocess failure is audited",
        )

        for filename, payload in [
            ("broken.docx", b"not a zip"),
            ("broken.pdf", b"not a pdf"),
            ("broken.png", b"not a png"),
            ("broken.jpg", b"not a jpg"),
        ]:
            broken = client.post(
                f"/teacher/assignments/{upload_assignment.assignment_id}/students/{target_a.student_id}/exam-upload",
                data={"exam_file": (BytesIO(payload), filename)},
                content_type="multipart/form-data",
            )
            assert_true(broken.status_code == 302, f"{filename} rejected without 500")

        large = client.post(
            f"/teacher/assignments/{upload_assignment.assignment_id}/students/{target_a.student_id}/exam-upload",
            data={"exam_file": (BytesIO(b"0" * (21 * 1024 * 1024)), "large.pdf")},
            content_type="multipart/form-data",
        )
        assert_true(large.status_code == 302, "large upload rejected")
        client.post("/logout")

        login(client, "admin001")
        class_ = Class.query.first()
        new_no = f"{class_.class_code}99"
        admin_file = workbook_file(["student_no", "name", "class_code"], [[new_no, "顾南星", class_.class_code]])
        admin_resp = client.post(
            "/admin/import/students",
            data={"data_file": (admin_file, "students.xlsx")},
            content_type="multipart/form-data",
        )
        assert_true(admin_resp.status_code == 302 and Student.query.filter_by(student_no=new_no).first(), "admin imports student")
        duplicate_file = workbook_file(["student_no", "name", "class_code"], [[new_no, "顾南星", class_.class_code]])
        duplicate_resp = client.post(
            "/admin/import/students",
            data={"data_file": (duplicate_file, "students.xlsx")},
            content_type="multipart/form-data",
        )
        assert_true("import-errors" in duplicate_resp.headers["Location"], "duplicate import rejected")
        admin_page = client.get("/admin/home").get_data(as_text=True)
        assert_true("fan-nav" in admin_page and "阶段 5" not in admin_page and "阶段 6" not in admin_page, "fan nav and no phase subtitle")
        assert_true("AI 与设置" in admin_page, "admin fan nav items")
        assert_true('class="user-nav"' in admin_page and "用户权限</a>" not in admin_page.split('class="user-nav"')[1].split("</nav>")[0], "top business nav removed")
        users_page = client.get("/admin/users").get_data(as_text=True)
        assert_true(
            "resource=teacher" in users_page
            and "resource=student" in users_page
            and "resource=admin" in users_page,
            "users grouped by role resources",
        )
        ai_status = client.get("/admin/ai-status").get_data(as_text=True)
        assert_true("综合建议" not in ai_status and "teacher_class" not in ai_status, "ai status hides content and internal type")
        client.post("/logout")

        login(client, Student.query.first().student_no)
        student_page = client.get("/student/home").get_data(as_text=True)
        assert_true("导出" not in student_page and "fan-nav" in student_page, "student has no export")
        dashboard = client.get("/student/dashboard").get_data(as_text=True)
        assert_true("radar-web" in dashboard and "薄弱课程词云" in dashboard, "student spider radar and word cloud")
        client.post("/logout")

        login(client, "T001")
        logs_page = client.get("/teacher/audit-logs").get_data(as_text=True)
        assert_true("login_success" not in logs_page and "登录成功" not in logs_page, "teacher audit hides login logs")
        assert_true("teacher_publish_grades" not in logs_page, "teacher audit hides internal operation code")
        client.post("/logout")

        css = (ROOT / "app" / "static" / "css" / "main.css").read_text(encoding="utf-8")
        js = (ROOT / "app" / "static" / "js" / "fan_nav.js").read_text(encoding="utf-8")
        base_template = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
        assert_true("--x:0px;--y:-178px" in base_template and "translate(var(--x), var(--y))" in css, "fan nav opens upward with fixed coordinates")
        assert_true("width: 96px" in css and "height: 96px" in css, "fan nav disk keeps a large touch target")
        assert_true("setOpen(!nav.classList.contains(\"open\"))" in js and "setOpen(false)" in js, "fan nav toggles and closes")
        assert_true("detail-expander" in (ROOT / "app" / "templates" / "teacher" / "dashboard.html").read_text(encoding="utf-8"), "knowledge rows can expand")
        assert_true("message-close" in admin_page and "setTimeout(dismiss, 5000)" in js, "flash auto close")
        assert_true(
            all(
                token in css
                for token in [
                    "--theme-control-bg: #f6f0dc",
                    "--theme-control-text: #193f34",
                    "--theme-control-bg: #283b34",
                    "--theme-control-text: #f6e5ad",
                    "html[data-theme] .inline-editor summary",
                    "html[data-theme] .detail-expander summary",
                    "html[data-theme] .list-collapse-toggle",
                    "summary:focus-visible",
                ]
            ),
            "light and dark themes provide high-contrast interactive controls",
        )
        assert_true(
            'content: "›"' in css
            and ".detail-expander[open] summary::after" in css
            and ".inline-editor[open] summary::after" in css,
            "expand controls expose a visible open state",
        )

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase6 verification passed")


if __name__ == "__main__":
    main()
