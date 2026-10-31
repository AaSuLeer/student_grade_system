from app.extensions import db
from app.models import Grade, PublishEvent, TeachingAssignment
from app.services.grade_service import (
    COMPONENTS,
    active_components,
    assignment_publish_status,
    assignment_students,
    calculate_total_and_point,
    get_active_template,
)


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def assignment_for(teacher_no, published):
    assignments = (
        TeachingAssignment.query.join(TeachingAssignment.teacher)
        .filter_by(teacher_no=teacher_no)
        .order_by(TeachingAssignment.assignment_id)
        .all()
    )
    return next(
        assignment
        for assignment in assignments
        if (assignment_publish_status(assignment)["state"] == "published") == published
    )


def complete_assignment_drafts(assignment):
    template = get_active_template(assignment.course_id)
    active_fields = {item[0] for item in active_components(template)}
    for student in assignment_students(assignment):
        scores = {
            score_field: 80 if score_field in active_fields else None
            for score_field, _weight_field, _label in COMPONENTS
        }
        total_score, grade_point = calculate_total_and_point(scores, template)
        grade = Grade(
            student_id=student.student_id,
            assignment_id=assignment.assignment_id,
            grade_status="draft",
            total_score=total_score,
            grade_point=grade_point,
        )
        for field, value in scores.items():
            setattr(grade, field, value)
        db.session.add(grade)
    db.session.commit()


def test_incomplete_assignment_disables_publish_and_backend_rejects(app, client):
    with app.app_context():
        assignment = assignment_for("T001", published=False)
        assignment_id = assignment.assignment_id

    login(client, "T001")
    page = client.get(f"/teacher/assignments/{assignment_id}/grades")
    html = page.get_data(as_text=True)
    assert "尚未满足发布条件" in html
    assert "data-publish-dialog-open disabled" in html

    response = client.post(
        f"/teacher/assignments/{assignment_id}/grades/publish",
        follow_redirects=True,
    )
    assert "存在缺失成绩，不能发布" in response.get_data(as_text=True)
    with app.app_context():
        assert PublishEvent.query.filter_by(assignment_id=assignment_id).count() == 0


def test_ready_assignment_publishes_once_and_page_becomes_locked(app, client):
    with app.app_context():
        assignment = assignment_for("T001", published=False)
        assignment_id = assignment.assignment_id
        complete_assignment_drafts(assignment)
        assert assignment_publish_status(assignment)["state"] == "draft_ready"

    login(client, "T001")
    ready_page = client.get(f"/teacher/assignments/{assignment_id}/grades")
    ready_html = ready_page.get_data(as_text=True)
    assert "已满足发布条件" in ready_html
    assert "确认发布正式成绩？" in ready_html
    assert "data-publish-form" in ready_html

    published_page = client.post(
        f"/teacher/assignments/{assignment_id}/grades/publish",
        follow_redirects=True,
    )
    published_html = published_page.get_data(as_text=True)
    assert "成绩已发布，学生端现已可见" in published_html
    assert "查看正式成绩" in published_html
    assert 'readonly aria-readonly="true"' in published_html
    assert "data-publish-dialog-open" not in published_html

    repeated = client.post(
        f"/teacher/assignments/{assignment_id}/grades/publish",
        follow_redirects=True,
    )
    assert "该授课任务的成绩已经发布" in repeated.get_data(as_text=True)
    with app.app_context():
        assert PublishEvent.query.filter_by(assignment_id=assignment_id).count() == 1


def test_assignment_list_shows_publish_state_labels(app, client):
    login(client, "T001")
    html = client.get("/teacher/assignments").get_data(as_text=True)
    assert "assignment-status published" in html
    assert "assignment-status incomplete" in html
