from app.models import TeachingAssignment, User
from app.services.exam_analysis_service import exam_upload_rows


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def test_exam_upload_links_are_visible_and_open_target_pages(app, client):
    with app.app_context():
        teacher = User.query.filter_by(username="T001").one().teacher
        assignment = (
            TeachingAssignment.query.filter_by(teacher_id=teacher.teacher_id)
            .order_by(TeachingAssignment.assignment_id)
            .first()
        )
        assignment_id = assignment.assignment_id
        student_ids = [
            row["student"].student_id for row in exam_upload_rows(assignment)
        ]

    login(client, "T001")
    listing = client.get(
        f"/teacher/assignments/{assignment_id}/knowledge-upload"
    )
    html = listing.get_data(as_text=True)
    assert listing.status_code == 200
    assert 'class="exam-upload-table" data-list-collapse="off"' in html
    assert html.count("data-exam-upload-link") == len(student_ids)

    for student_id in student_ids:
        response = client.get(
            f"/teacher/assignments/{assignment_id}/students/{student_id}/exam-upload"
        )
        assert response.status_code == 200
        assert 'name="exam_file"' in response.get_data(as_text=True)
