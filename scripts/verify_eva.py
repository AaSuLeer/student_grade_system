import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.extensions import db
from app.models import AICallLog, Student, User
from app.services.eva_service import RATE_BUCKETS, build_messages
from app.services.seed import seed_demo_data


def assert_true(condition, message):
    if not condition:
        raise AssertionError(message)


def login(client, username):
    return client.post("/login", data={"username": username, "password": "000000"})


def stream_text(response):
    return response.get_data(as_text=True)


def main():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_demo_data()
        client = app.test_client()

        denied = client.post("/ai/eva/stream", json={"message": "你好"})
        assert_true(denied.status_code == 401, "anonymous request rejected")
        login_page = client.get("/login").get_data(as_text=True)
        assert_true("data-eva-root" not in login_page, "Eva hidden on login page")

        role_users = [("student", "092301101"), ("teacher", "T001"), ("admin", "admin001")]
        for role, username in role_users:
            RATE_BUCKETS.clear()
            login(client, username)
            page = client.get(f"/{role}/home").get_data(as_text=True)
            assert_true("data-eva-root" in page and "eva_avatar.png" in page, f"Eva visible for {role}")
            response = client.post(
                "/ai/eva/stream",
                json={"message": "解释当前页面", "history": [], "current_path": f"/{role}/home"},
            )
            body = stream_text(response)
            assert_true(response.status_code == 200, f"{role} stream status")
            assert_true("event: meta" in body and "event: delta" in body and "event: done" in body, f"{role} SSE events")
            client.post("/logout")

        student_user = User.query.filter_by(username="092301101").first()
        student = Student.query.filter_by(user_id=student_user.user_id).first()
        messages, field_count = build_messages(
            student_user,
            "解释我的绩点",
            [],
            "/student/dashboard",
        )
        model_context = json.dumps(messages, ensure_ascii=False)
        assert_true(student.name not in model_context, "student name removed from model context")
        assert_true(student.student_no not in model_context, "student number removed from model context")
        assert_true("student_id" not in model_context and "user_id" not in model_context, "internal IDs removed")
        assert_true(messages[-1]["content"] == "解释我的绩点", "current question preserved")
        assert_true(
            sum(len(item["content"]) for item in messages[1:]) <= 6000 and field_count >= 0,
            "context limit and field count",
        )

        RATE_BUCKETS.clear()
        login(client, "admin001")
        empty = client.post("/ai/eva/stream", json={"message": ""})
        assert_true(empty.status_code == 400, "empty message rejected")
        long_message = client.post("/ai/eva/stream", json={"message": "a" * 501})
        assert_true(long_message.status_code == 400, "long message rejected")
        navigation = client.post(
            "/ai/eva/stream",
            json={"message": "带我去教学配置", "current_path": "/admin/home", "history": []},
        )
        navigation_body = stream_text(navigation)
        assert_true("event: navigation" in navigation_body and "/admin/teaching" in navigation_body, "safe navigation returned")
        assert_true(AICallLog.query.filter_by(call_type="eva_chat").count() >= 4, "Eva logs recorded")

        RATE_BUCKETS.clear()
        for _ in range(10):
            response = client.post("/ai/eva/stream", json={"message": "系统帮助", "history": [], "current_path": "/admin/home"})
            assert_true(response.status_code == 200, "allowed request")
            response.get_data()
        limited = client.post("/ai/eva/stream", json={"message": "系统帮助"})
        assert_true(limited.status_code == 429, "rate limit enforced")

        js = (ROOT / "app" / "static" / "js" / "eva_chat.js").read_text(encoding="utf-8")
        css = (ROOT / "app" / "static" / "css" / "main.css").read_text(encoding="utf-8")
        assert_true("sessionStorage" in js and "getReader()" in js, "session history and streaming frontend")
        assert_true("pointerdown" in js and "POSITION_KEY" in js, "draggable window")
        assert_true(".eva-window" in css and "@media (max-width: 720px)" in css, "Eva responsive styles")

        db.session.remove()
        db.drop_all()
        db.engine.dispose()

    print("Eva verification passed")


if __name__ == "__main__":
    main()
