import smtplib
from email.message import EmailMessage

from flask import current_app


def send_password_reset(email, reset_url):
    """Send a reset message, or retain it in the local development outbox."""
    app = current_app
    if app.config["APP_ENV"] != "production" or app.testing:
        app.extensions.setdefault("mail_outbox", []).append({
            "to": email,
            "subject": "共荐 FairReach · 重置密码",
            "reset_url": reset_url,
        })
        return True

    host = app.config.get("SMTP_HOST")
    if not host:
        app.logger.error("SMTP_HOST 未配置，密码重置邮件未能发送")
        return False
    message = EmailMessage()
    message["Subject"] = "共荐 FairReach · 重置密码"
    message["From"] = app.config["SMTP_FROM"]
    message["To"] = email
    message.set_content(
        "我们收到了您的密码重置请求。请在 30 分钟内打开以下链接设置新密码：\n\n"
        f"{reset_url}\n\n如果这不是您发起的请求，请忽略本邮件。链接只能使用一次。"
    )
    try:
        with smtplib.SMTP(host, app.config["SMTP_PORT"], timeout=10) as smtp:
            if app.config["SMTP_USE_TLS"]:
                smtp.starttls()
            if app.config["SMTP_USERNAME"]:
                smtp.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        app.logger.exception("密码重置邮件发送失败")
        return False
