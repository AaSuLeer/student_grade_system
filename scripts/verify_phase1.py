import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import Admin, AuditLog, Student, Teacher, User
from app.services.seed import seed_demo_data


def login(client, username, password="000000"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()

        users = {user.username: user for user in User.query.all()}
        assert_true({"admin001", "T001", "092301101"}.issubset(users), "seed users missing")
        assert_true(
            all(user.password_hash != "000000" for user in users.values()),
            "plain text password found",
        )
        assert_true(Admin.query.filter_by(user_id=users["admin001"].user_id).one(), "admin bind")
        assert_true(Teacher.query.filter_by(user_id=users["T001"].user_id).one(), "teacher bind")
        assert_true(
            Student.query.filter_by(user_id=users["092301101"].user_id).one(), "student bind"
        )

        client = app.test_client()

        assert_true(login(client, "admin001").headers["Location"].endswith("/admin/home"), "admin login")
        client.post("/logout")
        assert_true(login(client, "T001").headers["Location"].endswith("/teacher/home"), "teacher login")
        client.post("/logout")
        assert_true(
            login(client, "092301101").headers["Location"].endswith("/student/home"),
            "student login",
        )

        client.post("/logout")
        assert_true("/login" in client.get("/student/home").headers["Location"], "anonymous redirect")

        login(client, "092301101")
        assert_true(client.get("/teacher/home").status_code == 403, "student denied teacher page")
        client.post("/logout")

        login(client, "T001")
        assert_true(client.get("/admin/home").status_code == 403, "teacher denied admin page")
        client.post("/logout")

        disabled = User.query.filter_by(username="T001").one()
        disabled.is_active_account = False
        db.session.commit()
        assert_true(login(client, "T001").status_code == 403, "disabled user denied")
        disabled.is_active_account = True
        db.session.commit()

        login(client, "092301101")
        changed = client.post(
            "/change-password",
            data={
                "old_password": "000000",
                "new_password": "123456",
                "confirm_password": "123456",
            },
        )
        assert_true(changed.status_code == 302, "password change")
        client.post("/logout")
        assert_true(login(client, "092301101", "000000").status_code == 401, "old password rejected")
        assert_true(login(client, "092301101", "123456").status_code == 302, "new password accepted")
        client.post("/logout")

        login(client, "admin001", "bad-password")
        login(client, "admin001")
        client.post("/logout")
        operations = {log.operation_type for log in AuditLog.query.all()}
        assert_true("login_failed" in operations, "login_failed audit")
        assert_true("login_success" in operations, "login_success audit")
        assert_true("change_password" in operations, "change_password audit")
        assert_true("logout" in operations, "logout audit")

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("phase1 verification passed")


if __name__ == "__main__":
    main()
