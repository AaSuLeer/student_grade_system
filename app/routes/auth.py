from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db
from app.models import User
from app.utils.audit import write_audit_log


auth_bp = Blueprint("auth", __name__)


def _role_home(role):
    if role == "student":
        return "student.home"
    if role == "teacher":
        return "teacher.home"
    return "admin.home"


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for(_role_home(current_user.role)))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()

        if not user or not user.check_password(password):
            write_audit_log(
                "login_failed",
                "failed",
                "用户名或密码错误",
                username=username,
                role=user.role if user else None,
            )
            db.session.commit()
            flash("用户名或密码错误。", "error")
            return render_template("login.html"), 401

        if not user.is_active_account:
            write_audit_log("login_failed", "failed", "账号已禁用", user=user)
            db.session.commit()
            flash("账号已禁用，请联系管理员。", "error")
            return render_template("login.html"), 403

        login_user(user)
        write_audit_log("login_success", "success", "登录成功", user=user)
        db.session.commit()
        return redirect(url_for(_role_home(user.role)))

    return render_template("login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    write_audit_log("logout", "success", "退出登录")
    db.session.commit()
    logout_user()
    flash("已退出登录。", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_user.check_password(old_password):
            flash("旧密码不正确。", "error")
            return render_template("change_password.html"), 400
        if len(new_password) < 6:
            flash("新密码至少 6 位。", "error")
            return render_template("change_password.html"), 400
        if new_password != confirm_password:
            flash("两次输入的新密码不一致。", "error")
            return render_template("change_password.html"), 400

        current_user.set_password(new_password)
        write_audit_log("change_password", "success", "修改密码")
        db.session.commit()
        flash("密码已修改，请使用新密码登录。", "success")
        return redirect(url_for(_role_home(current_user.role)))

    return render_template("change_password.html")
