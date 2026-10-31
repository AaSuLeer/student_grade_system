from app.extensions import db
from app.models import Admin, AuditLog, Student, Teacher, User


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def test_seed_accounts_are_created_and_passwords_are_hashed(app):
    with app.app_context():
        users = {user.username: user for user in User.query.all()}
        assert {"admin001", "T001", "092301101"}.issubset(users)
        assert all(user.password_hash != "000000" for user in users.values())
        assert users["admin001"].check_password("000000")
        assert Admin.query.filter_by(user_id=users["admin001"].user_id).one()
        assert Teacher.query.filter_by(user_id=users["T001"].user_id).one()
        assert Student.query.filter_by(user_id=users["092301101"].user_id).one()


def test_three_roles_login_to_their_home_pages(client):
    assert login(client, "admin001").headers["Location"].endswith("/admin/home")
    client.post("/logout")
    assert login(client, "T001").headers["Location"].endswith("/teacher/home")
    client.post("/logout")
    assert login(client, "092301101").headers["Location"].endswith("/student/home")


def test_anonymous_access_redirects_to_login(client):
    response = client.get("/student/home")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_cross_role_access_is_forbidden(client):
    login(client, "092301101")
    assert client.get("/teacher/home").status_code == 403
    client.post("/logout")
    login(client, "T001")
    assert client.get("/admin/home").status_code == 403


def test_disabled_user_cannot_login(app, client):
    with app.app_context():
        user = User.query.filter_by(username="T001").one()
        user.is_active_account = False
        db.session.commit()

    response = login(client, "T001")
    assert response.status_code == 403


def test_logout_protects_pages(client):
    login(client, "admin001")
    client.post("/logout")
    response = client.get("/admin/home")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_change_password_invalidates_old_password(client):
    login(client, "092301101")
    response = client.post(
        "/change-password",
        data={
            "old_password": "000000",
            "new_password": "123456",
            "confirm_password": "123456",
        },
    )
    assert response.status_code == 302
    client.post("/logout")
    assert login(client, "092301101", "000000").status_code == 401
    assert login(client, "092301101", "123456").status_code == 302


def test_login_failure_and_audit_logs(app, client):
    login(client, "admin001", "bad-password")
    login(client, "admin001")
    client.post(
        "/change-password",
        data={
            "old_password": "000000",
            "new_password": "654321",
            "confirm_password": "654321",
        },
    )
    client.post("/logout")

    with app.app_context():
        operations = {log.operation_type for log in AuditLog.query.all()}
        assert "login_failed" in operations
        assert "login_success" in operations
        assert "change_password" in operations
        assert "logout" in operations
