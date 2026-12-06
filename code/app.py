import argparse
import functools
import hashlib
import json
import os
import re
import secrets
import uuid
from datetime import timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request,
    session, url_for,
)
from psycopg.errors import UniqueViolation
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    ADMIN_ID, as_datetime, business_date, get_db, increment_daily_stats, init_app as init_db_app,
    init_db, iso, log_audit, query_db, stable_id, utcnow,
)
from recommendation import FeedError, generate_feed, published_rule
from mailer import send_password_reset


BASE_DIR = Path(__file__).resolve().parent
PLATFORMS = {
    "bilibili": {"label": "B站", "domains": {"bilibili.com", "www.bilibili.com", "b23.tv"}},
    "xiaohongshu": {"label": "小红书", "domains": {"xiaohongshu.com", "www.xiaohongshu.com", "xhslink.com"}},
    "douyin": {"label": "抖音", "domains": {"douyin.com", "www.douyin.com", "v.douyin.com"}},
}
STATUS_LABELS = {"pending": "待审核", "approved": "已推荐", "rejected": "已拒绝", "taken_down": "已下架"}


def email_rate_key():
    email = request.form.get("email", "").strip().lower()[:254]
    return "email:" + hashlib.sha256(email.encode()).hexdigest()


def token_rate_key():
    token = request.view_args.get("token", "") if request.view_args else ""
    return "reset:" + hashlib.sha256(token.encode()).hexdigest()


def failed_login_response(response):
    return response.status_code == 200


def normalize_external_url(platform, raw_url):
    if platform not in PLATFORMS:
        raise ValueError("暂不支持该来源平台")
    try:
        parsed = urlsplit((raw_url or "").strip())
        _port = parsed.port
    except ValueError as exc:
        raise ValueError("作品链接格式不正确") from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in PLATFORMS[platform]["domains"]:
        raise ValueError("仅支持平台白名单内的 HTTPS 作品链接")
    if parsed.username or parsed.password or _port not in (None, 443):
        raise ValueError("链接包含不安全的端口或用户信息")
    query = urlencode([
        (key, value) for key, value in __import__("urllib.parse", fromlist=["parse_qsl"]).parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"spm_id_from", "share_source"}
    ])
    return urlunsplit(("https", host, parsed.path or "/", query, ""))


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    environment = os.environ.get("APP_ENV", "development")
    production = environment == "production"
    secret_key = os.environ.get("FLASK_SECRET_KEY", "" if production else "fairreach-local-development-only")
    if production and len(secret_key) < 32:
        raise RuntimeError("生产环境必须设置至少 32 字符的 FLASK_SECRET_KEY")
    app.config.from_mapping(
        APP_ENV=environment,
        SECRET_KEY=secret_key,
        DATABASE_URL=os.environ.get("DATABASE_URL", "postgresql://feng@127.0.0.1:5432/fairreach"),
        CSRF_ENABLED=True,
        AUTO_INIT_DB=not production,
        SEED_DEMO_DATA=not production,
        DB_POOL_MIN_SIZE=int(os.environ.get("DB_POOL_MIN_SIZE", "1")),
        DB_POOL_MAX_SIZE=int(os.environ.get("DB_POOL_MAX_SIZE", "10")),
        DB_POOL_TIMEOUT=float(os.environ.get("DB_POOL_TIMEOUT", "10")),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=production,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        PREFERRED_URL_SCHEME="https" if production else "http",
        SMTP_HOST=os.environ.get("SMTP_HOST", ""),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        SMTP_FROM=os.environ.get("SMTP_FROM", "FairReach <no-reply@localhost>"),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "1") == "1",
        RATELIMIT_STORAGE_URI=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
        RATELIMIT_ENABLED=os.environ.get("RATELIMIT_ENABLED", "1") == "1",
        RATELIMIT_HEADERS_ENABLED=False,
        RATELIMIT_SWALLOW_ERRORS=False,
    )
    if os.environ.get("TRUSTED_HOSTS"):
        app.config["TRUSTED_HOSTS"] = [host.strip() for host in os.environ["TRUSTED_HOSTS"].split(",") if host.strip()]
    if test_config:
        app.config.update(test_config)
    limiter = Limiter(key_func=get_remote_address)
    limiter.init_app(app)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    init_db_app(app)
    if os.environ.get("TRUST_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.before_request
    def prepare_request():
        g.request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))[:120]
        if request.endpoint == "static":
            return
        user_id = session.get("user_id")
        g.user = query_db("SELECT * FROM users WHERE id = ? AND status = 'active'", (user_id,), one=True) if user_id else None
        if g.user and session.get("auth_version") != g.user["auth_version"]:
            session.pop("user_id", None)
            session.pop("auth_version", None)
            g.user = None
        viewer_id = session.get("viewer_id")
        viewer = query_db(
            "SELECT * FROM viewer_sessions WHERE id = ? AND expires_at > ?",
            (viewer_id, iso()), one=True,
        ) if viewer_id else None
        if not viewer:
            viewer_id = str(uuid.uuid4())
            session["viewer_id"] = viewer_id
            now = utcnow()
            get_db().execute(
                """INSERT INTO viewer_sessions
                (id, user_id, token_hash, first_seen_at, last_seen_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    viewer_id, g.user["id"] if g.user else None,
                    hashlib.sha256(viewer_id.encode()).hexdigest(), iso(now), iso(now),
                    iso(now + timedelta(days=30)),
                ),
            )
            get_db().commit()
        else:
            get_db().execute("UPDATE viewer_sessions SET last_seen_at = ? WHERE id = ?", (iso(), viewer_id))
        g.viewer_id = viewer_id

    @app.before_request
    def csrf_protect():
        if not app.config["CSRF_ENABLED"] or request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        if not expected or not supplied or not secrets.compare_digest(expected, supplied):
            abort(400, description="安全令牌已失效，请刷新页面后重试。")

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'"
        )
        response.headers["X-Request-ID"] = g.get("request_id", "")
        return response

    @app.context_processor
    def template_context():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_urlsafe(32)
            return session["csrf_token"]
        return {
            "csrf_token": csrf_token,
            "current_user": g.get("user"),
            "platforms": PLATFORMS,
            "status_labels": STATUS_LABELS,
        }

    @app.template_filter("datetime_cn")
    def datetime_cn(value):
        if not value:
            return "—"
        return value[:16].replace("T", " ")

    def login_required(view):
        @functools.wraps(view)
        def wrapped(**kwargs):
            if not g.user:
                if request.path.startswith("/api/"):
                    return jsonify({"error": {"code": "AUTH_REQUIRED", "message": "请先登录"}}), 401
                flash("登录后即可继续操作。", "info")
                return redirect(url_for("login"))
            return view(**kwargs)
        return wrapped

    def roles_required(*roles):
        def decorator(view):
            @functools.wraps(view)
            @login_required
            def wrapped(**kwargs):
                if g.user["role"] not in roles:
                    abort(403)
                return view(**kwargs)
            return wrapped
        return decorator

    def platform_stats():
        return query_db(
            """SELECT COUNT(DISTINCT p.id) AS works, COUNT(DISTINCT p.creator_id) AS creators,
               COALESCE(SUM(s.impressions), 0) AS impressions,
               COALESCE(SUM(s.valid_outbound_clicks), 0) AS clicks
               FROM posts p LEFT JOIN post_stats_daily s ON s.post_id = p.id
               WHERE p.status = 'approved'""",
            one=True,
        )

    @app.get("/")
    def index():
        categories = query_db("SELECT * FROM categories WHERE enabled = TRUE ORDER BY sort_order")
        rule, config = published_rule()
        stats = platform_stats()
        return render_template("index.html", categories=categories, rule=rule, config=config, stats=stats)

    @app.get("/fairness")
    def fairness():
        rule, config = published_rule()
        stats = platform_stats()
        recent = query_db(
            """SELECT fi.pool, COUNT(ie.id) AS impressions FROM feed_items fi
            LEFT JOIN impression_events ie ON ie.feed_item_id = fi.id AND ie.is_valid = TRUE
            GROUP BY fi.pool"""
        )
        pool_stats = {row["pool"]: row["impressions"] for row in recent}
        audits = query_db("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 8")
        return render_template("fairness.html", rule=rule, config=config, stats=stats, pool_stats=pool_stats, audits=audits)

    @app.get("/posts/<post_id>")
    def post_detail(post_id):
        post = query_db(
            """SELECT p.*, cp.display_name, c.name AS category_name FROM posts p
            JOIN creator_profiles cp ON cp.user_id = p.creator_id
            JOIN categories c ON c.id = p.category_id WHERE p.id = ?""",
            (post_id,), one=True,
        )
        if not post:
            abort(404)
        if post["status"] != "approved" and (not g.user or (g.user["id"] != post["creator_id"] and g.user["role"] not in {"admin", "moderator", "operator"})):
            abort(404)
        stats = query_db(
            """SELECT COALESCE(SUM(impressions),0) AS impressions,
            COALESCE(SUM(unique_impressions),0) AS unique_impressions,
            COALESCE(SUM(valid_outbound_clicks),0) AS clicks
            FROM post_stats_daily WHERE post_id = ?""",
            (post_id,), one=True,
        )
        tags = query_db("SELECT t.name FROM tags t JOIN post_tags pt ON pt.tag_id = t.id WHERE pt.post_id = ?", (post_id,))
        return render_template("post_detail.html", post=post, stats=stats, tags=tags)

    @app.get("/cover/<post_id>.svg")
    def cover_art(post_id):
        post = query_db("SELECT * FROM posts WHERE id = ?", (post_id,), one=True)
        if not post:
            abort(404)
        if post["status"] != "approved" and (not g.user or g.user["id"] != post["creator_id"]):
            abort(404)
        palettes = [("#79f2c0", "#123f38"), ("#ffbf69", "#49301c"), ("#70d6ff", "#17364a"), ("#f497b6", "#492438")]
        accent, deep = palettes[int(hashlib.sha256(post_id.encode()).hexdigest(), 16) % len(palettes)]
        title = escape(post["title"][:22])
        category = query_db("SELECT name FROM categories WHERE id = ?", (post["category_id"],), one=True)["name"]
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 460" role="img" aria-label="{title}">
        <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{deep}"/><stop offset="1" stop-color="#0c1517"/></linearGradient>
        <pattern id="p" width="42" height="42" patternUnits="userSpaceOnUse"><circle cx="4" cy="4" r="2" fill="{accent}" opacity=".25"/></pattern></defs>
        <rect width="800" height="460" rx="28" fill="url(#g)"/><rect width="800" height="460" fill="url(#p)"/>
        <path d="M-40 390 C160 140 300 520 510 230 S760 110 850 190" fill="none" stroke="{accent}" stroke-width="3" opacity=".7"/>
        <circle cx="640" cy="110" r="74" fill="none" stroke="{accent}" opacity=".35"/><circle cx="640" cy="110" r="42" fill="{accent}" opacity=".12"/>
        <text x="48" y="70" fill="{accent}" font-size="20" font-family="sans-serif" letter-spacing="4">FAIRREACH / {escape(category)}</text>
        <text x="48" y="360" fill="#eef8f3" font-size="34" font-weight="700" font-family="sans-serif">{title}</text>
        <text x="48" y="408" fill="#b8cbc3" font-size="18" font-family="sans-serif">演示作品 · 独立发现入口</text></svg>"""
        response = app.response_class(svg, mimetype="image/svg+xml")
        response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            display_name = request.form.get("display_name", "").strip()
            password = request.form.get("password", "")
            if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                flash("请输入有效邮箱。", "error")
            elif not 2 <= len(display_name) <= 30:
                flash("创作者昵称需为 2–30 个字符。", "error")
            elif len(password) < 10:
                flash("密码至少需要 10 个字符。", "error")
            elif query_db("SELECT id FROM users WHERE email = ?", (email,), one=True):
                flash("该邮箱已经注册，请直接登录。", "error")
            else:
                user_id = str(uuid.uuid4())
                db = get_db()
                db.execute(
                    "INSERT INTO users (id, email, password_hash, role, status, created_at) VALUES (?, ?, ?, 'creator', 'active', ?)",
                    (user_id, email, generate_password_hash(password), iso()),
                )
                db.execute(
                    "INSERT INTO creator_profiles (user_id, display_name, bio, updated_at) VALUES (?, ?, '', ?)",
                    (user_id, display_name, iso()),
                )
                db.execute("UPDATE viewer_sessions SET user_id = ? WHERE id = ?", (user_id, g.viewer_id))
                log_audit("user.register", "user", user_id, user_id, request_id=g.request_id)
                db.commit()
                session["user_id"] = user_id
                session["auth_version"] = 0
                flash("创作者账户已创建，欢迎加入共荐。", "success")
                return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="register")

    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit(
        "5 per 15 minutes", key_func=email_rate_key, methods=["POST"],
        deduct_when=failed_login_response,
        error_message="登录失败次数过多，请 15 分钟后重试。",
    )
    @limiter.limit(
        "30 per hour", methods=["POST"], deduct_when=failed_login_response,
        error_message="当前网络登录失败次数过多，请稍后重试。",
    )
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            user = query_db("SELECT * FROM users WHERE email = ? AND status = 'active'", (email,), one=True)
            if not user or not check_password_hash(user["password_hash"], request.form.get("password", "")):
                flash("邮箱或密码不正确。", "error")
            else:
                session["user_id"] = user["id"]
                session["auth_version"] = user["auth_version"]
                get_db().execute("UPDATE viewer_sessions SET user_id = ? WHERE id = ?", (user["id"], g.viewer_id))
                get_db().commit()
                flash(f"欢迎回来，{user['email']}。", "success")
                return redirect(url_for("admin" if user["role"] in {"admin", "moderator", "operator"} else "dashboard"))
        return render_template("auth.html", mode="login")

    @app.post("/logout")
    @login_required
    def logout():
        get_db().execute("UPDATE viewer_sessions SET user_id = NULL WHERE id = ?", (g.viewer_id,))
        get_db().commit()
        session.pop("user_id", None)
        session.pop("auth_version", None)
        flash("已安全退出。", "info")
        return redirect(url_for("index"))

    def forgot_password_response():
        flash("如果该邮箱对应有效账户，重置说明将发送至邮箱。请检查收件箱。", "info")
        return redirect(url_for("forgot_password"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    @limiter.limit("3 per hour", key_func=email_rate_key, methods=["POST"])
    @limiter.limit("10 per hour", methods=["POST"])
    def forgot_password():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            user = query_db("SELECT id, email FROM users WHERE email = ? AND status = 'active'", (email,), one=True)
            if user:
                raw_token = secrets.token_urlsafe(32)
                now = utcnow()
                reset_url = url_for("reset_password", token=raw_token, _external=True)
                db = get_db()
                db.execute(
                    """INSERT INTO email_tokens
                    (id, user_id, purpose, token_hash, expires_at, created_at)
                    VALUES (?, ?, 'password_reset', ?, ?, ?)""",
                    (str(uuid.uuid4()), user["id"], hashlib.sha256(raw_token.encode()).hexdigest(),
                     iso(now + timedelta(minutes=30)), iso(now)),
                )
                log_audit("user.password_reset.request", "user", user["id"], user["id"], request_id=g.request_id)
                db.commit()
                send_password_reset(user["email"], reset_url)
            return forgot_password_response()
        return render_template("auth.html", mode="forgot")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    @limiter.limit("5 per 15 minutes", key_func=token_rate_key, methods=["POST"])
    @limiter.limit("20 per hour", methods=["POST"])
    def reset_password(token):
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        token_row = query_db(
            """SELECT et.*, u.email FROM email_tokens et JOIN users u ON u.id = et.user_id
            WHERE et.token_hash = ? AND et.purpose = 'password_reset' AND et.used_at IS NULL
              AND et.expires_at > ? AND u.status = 'active'""",
            (token_hash, iso()), one=True,
        )
        if not token_row:
            flash("重置链接无效、已使用或已过期，请重新申请。", "error")
            return render_template("auth.html", mode="reset", valid_token=False), 400
        if request.method == "POST":
            password = request.form.get("password", "")
            if len(password) < 10:
                flash("新密码至少需要 10 个字符。", "error")
            elif password != request.form.get("password_confirm", ""):
                flash("两次输入的密码不一致。", "error")
            else:
                db = get_db()
                consumed = db.execute(
                    "UPDATE email_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
                    (iso(), token_row["id"]),
                )
                if consumed.rowcount != 1:
                    db.rollback()
                    flash("重置链接已被使用，请重新申请。", "error")
                    return redirect(url_for("forgot_password"))
                db.execute(
                    "UPDATE users SET password_hash = ?, auth_version = auth_version + 1 WHERE id = ?",
                    (generate_password_hash(password), token_row["user_id"]),
                )
                db.execute("UPDATE viewer_sessions SET user_id = NULL WHERE user_id = ?", (token_row["user_id"],))
                log_audit("user.password_reset.complete", "user", token_row["user_id"], token_row["user_id"], request_id=g.request_id)
                db.commit()
                session.pop("user_id", None)
                session.pop("auth_version", None)
                flash("密码已更新，其他登录会话已失效。请使用新密码登录。", "success")
                return redirect(url_for("login"))
        return render_template("auth.html", mode="reset", valid_token=True, token=token)

    @app.route("/settings", methods=["GET", "POST"])
    @login_required
    def settings():
        if request.method == "POST":
            display_name = request.form.get("display_name", "").strip()
            bio = request.form.get("bio", "").strip()
            if not 2 <= len(display_name) <= 30:
                flash("公开昵称需为 2–30 个字符。", "error")
            elif len(bio) > 500:
                flash("个人简介不能超过 500 个字符。", "error")
            else:
                get_db().execute(
                    "UPDATE creator_profiles SET display_name = ?, bio = ?, updated_at = ? WHERE user_id = ?",
                    (display_name, bio, iso(), g.user["id"]),
                )
                log_audit("user.profile.update", "user", g.user["id"], g.user["id"], request_id=g.request_id)
                get_db().commit()
                flash("个人资料已保存。", "success")
                return redirect(url_for("settings"))
        profile = query_db("SELECT * FROM creator_profiles WHERE user_id = ?", (g.user["id"],), one=True)
        deletion = query_db(
            "SELECT * FROM account_deletion_requests WHERE user_id = ? AND status = 'pending'",
            (g.user["id"],), one=True,
        )
        return render_template("settings.html", profile=profile, deletion=deletion)

    @app.post("/settings/deletion-request")
    @login_required
    def request_account_deletion():
        reason = request.form.get("reason", "").strip()
        if len(reason) > 1000:
            flash("注销原因不能超过 1000 个字符。", "error")
            return redirect(url_for("settings"))
        request_id = str(uuid.uuid4())
        try:
            get_db().execute(
                """INSERT INTO account_deletion_requests (id, user_id, reason, created_at)
                VALUES (?, ?, ?, ?)""",
                (request_id, g.user["id"], reason, iso()),
            )
            log_audit("user.deletion.request", "account_deletion_request", request_id, g.user["id"], request_id=g.request_id)
            get_db().commit()
            flash("注销申请已提交，审核前您仍可取消。", "success")
        except UniqueViolation:
            get_db().rollback()
            flash("您已有一条待审核的注销申请。", "info")
        return redirect(url_for("settings"))

    @app.post("/settings/deletion-request/cancel")
    @login_required
    def cancel_account_deletion():
        deletion = query_db(
            "SELECT id FROM account_deletion_requests WHERE user_id = ? AND status = 'pending'",
            (g.user["id"],), one=True,
        )
        if not deletion:
            flash("当前没有可取消的注销申请。", "info")
        else:
            get_db().execute(
                "UPDATE account_deletion_requests SET status = 'cancelled', handled_at = ? WHERE id = ? AND status = 'pending'",
                (iso(), deletion["id"]),
            )
            log_audit("user.deletion.cancel", "account_deletion_request", deletion["id"], g.user["id"], request_id=g.request_id)
            get_db().commit()
            flash("注销申请已取消。", "success")
        return redirect(url_for("settings"))

    @app.route("/submit", methods=["GET", "POST"])
    @roles_required("creator", "admin")
    def submit_post():
        categories = query_db("SELECT * FROM categories WHERE enabled = TRUE ORDER BY sort_order")
        if request.method == "POST":
            form = request.form
            try:
                canonical = normalize_external_url(form.get("platform", ""), form.get("original_url", ""))
                title = form.get("title", "").strip()
                description = form.get("description", "").strip()
                category_id = form.get("category_id", "")
                if not 4 <= len(title) <= 80:
                    raise ValueError("标题需为 4–80 个字符")
                if not 10 <= len(description) <= 1200:
                    raise ValueError("简介需为 10–1200 个字符")
                if not query_db("SELECT id FROM categories WHERE id = ? AND enabled = TRUE", (category_id,), one=True):
                    raise ValueError("请选择有效分类")
                if form.get("rights_confirm") != "yes":
                    raise ValueError("请确认您拥有作品内容与封面的使用权")
                post_id = str(uuid.uuid4())
                now = iso()
                db = get_db()
                db.execute(
                    """INSERT INTO posts
                    (id, creator_id, platform, original_url, canonical_url, title, description,
                     category_id, status, published_at, created_at, updated_at, is_demo)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, FALSE)""",
                    (
                        post_id, g.user["id"], form.get("platform"), form.get("original_url").strip(),
                        canonical, title, description, category_id, now, now, now,
                    ),
                )
                for name in {part.strip() for part in form.get("tags", "").split(",") if part.strip()}:
                    if len(name) > 20:
                        continue
                    tag_id = stable_id("tag", name)
                    db.execute("INSERT INTO tags (id, name, slug) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (tag_id, name, name))
                    db.execute("INSERT INTO post_tags (post_id, tag_id) VALUES (?, ?)", (post_id, tag_id))
                log_audit("post.submit", "post", post_id, g.user["id"], {"title": title}, g.request_id)
                db.commit()
                flash("投稿已进入审核队列，通过后会获得探索机会。", "success")
                return redirect(url_for("dashboard"))
            except ValueError as exc:
                db.rollback()
                flash(str(exc), "error")
            except UniqueViolation:
                db.rollback()
                flash("您已经提交过这个作品链接。", "error")
        return render_template("submit.html", categories=categories)

    @app.get("/dashboard")
    @roles_required("creator", "admin")
    def dashboard():
        posts = query_db(
            """SELECT p.*, c.name AS category_name,
            COALESCE(SUM(s.impressions),0) AS impressions,
            COALESCE(SUM(s.unique_impressions),0) AS unique_impressions,
            COALESCE(SUM(s.valid_outbound_clicks),0) AS clicks
            FROM posts p JOIN categories c ON c.id = p.category_id
            LEFT JOIN post_stats_daily s ON s.post_id = p.id
            WHERE p.creator_id = ? GROUP BY p.id, c.name ORDER BY p.created_at DESC""",
            (g.user["id"],),
        )
        totals = {
            "impressions": sum(row["impressions"] for row in posts),
            "clicks": sum(row["clicks"] for row in posts),
            "approved": sum(1 for row in posts if row["status"] == "approved"),
        }
        appeals = query_db("SELECT * FROM appeals WHERE creator_id = ? ORDER BY created_at DESC", (g.user["id"],))
        return render_template("dashboard.html", posts=posts, totals=totals, appeals=appeals)

    @app.get("/api/v1/creator/dashboard")
    @roles_required("creator", "admin")
    def creator_dashboard_api():
        rows = query_db(
            """SELECT p.id, p.title, p.status, COALESCE(SUM(s.impressions),0) AS impressions,
            COALESCE(SUM(s.valid_outbound_clicks),0) AS clicks FROM posts p
            LEFT JOIN post_stats_daily s ON s.post_id = p.id WHERE p.creator_id = ? GROUP BY p.id""",
            (g.user["id"],),
        )
        return jsonify({"posts": [dict(row) for row in rows]})

    @app.get("/admin")
    @roles_required("admin", "moderator", "operator")
    def admin():
        pending = query_db(
            """SELECT p.*, cp.display_name, c.name AS category_name FROM posts p
            JOIN creator_profiles cp ON cp.user_id = p.creator_id JOIN categories c ON c.id = p.category_id
            WHERE p.status = 'pending' ORDER BY p.created_at"""
        )
        reports = query_db(
            """SELECT r.*, p.title, u.email AS reporter_email FROM reports r
            JOIN posts p ON p.id = r.post_id JOIN users u ON u.id = r.reporter_id
            WHERE r.status IN ('open','reviewing') ORDER BY r.created_at"""
        )
        appeals = query_db(
            """SELECT a.*, p.title, cp.display_name FROM appeals a JOIN posts p ON p.id = a.post_id
            JOIN creator_profiles cp ON cp.user_id = a.creator_id
            WHERE a.status IN ('open','reviewing') ORDER BY a.created_at"""
        )
        stats = platform_stats()
        audits = query_db("SELECT a.*, u.email FROM audit_logs a LEFT JOIN users u ON u.id = a.actor_id ORDER BY a.created_at DESC LIMIT 12")
        deletion_requests = query_db(
            """SELECT adr.*, u.email, cp.display_name FROM account_deletion_requests adr
            JOIN users u ON u.id = adr.user_id JOIN creator_profiles cp ON cp.user_id = adr.user_id
            WHERE adr.status = 'pending' ORDER BY adr.created_at"""
        )
        return render_template("admin.html", pending=pending, reports=reports, appeals=appeals, stats=stats, audits=audits, deletion_requests=deletion_requests)

    @app.post("/admin/deletion-requests/<request_id>/resolve")
    @roles_required("admin")
    def resolve_account_deletion(request_id):
        decision = request.form.get("decision", "")
        if decision not in {"approve", "reject"}:
            flash("无效的注销审核操作。", "error")
            return redirect(url_for("admin"))
        deletion = query_db(
            "SELECT * FROM account_deletion_requests WHERE id = ? AND status = 'pending' FOR UPDATE",
            (request_id,), one=True,
        )
        if not deletion:
            flash("该注销申请不存在或已被处理。", "error")
            return redirect(url_for("admin"))
        db = get_db()
        now = iso()
        target_status = "approved" if decision == "approve" else "rejected"
        db.execute(
            "UPDATE account_deletion_requests SET status = ?, handled_at = ?, handled_by = ? WHERE id = ?",
            (target_status, now, g.user["id"], request_id),
        )
        if decision == "approve":
            user_id = deletion["user_id"]
            posts = query_db("SELECT * FROM posts WHERE creator_id = ? AND status <> 'taken_down' FOR UPDATE", (user_id,))
            for post in posts:
                db.execute("UPDATE posts SET status = 'taken_down', updated_at = ? WHERE id = ?", (now, post["id"]))
                db.execute(
                    """INSERT INTO moderation_records
                    (id, post_id, reviewer_id, from_status, to_status, decision, reason, created_at)
                    VALUES (?, ?, ?, ?, 'taken_down', 'account_deletion', ?, ?)""",
                    (str(uuid.uuid4()), post["id"], g.user["id"], post["status"], "账户注销审核通过，作品退出公开推荐。", now),
                )
            db.execute(
                """UPDATE users SET email = ?, password_hash = ?, status = 'deleted', deleted_at = ?,
                auth_version = auth_version + 1 WHERE id = ?""",
                (f"deleted+{user_id}@deleted.invalid", generate_password_hash(secrets.token_urlsafe(32)), now, user_id),
            )
            db.execute(
                """UPDATE creator_profiles SET display_name = '已注销创作者', bio = '', avatar_key = NULL,
                verified_status = 'unverified', updated_at = ? WHERE user_id = ?""",
                (now, user_id),
            )
            db.execute("UPDATE viewer_sessions SET user_id = NULL WHERE user_id = ?", (user_id,))
        log_audit(
            f"user.deletion.{decision}", "account_deletion_request", request_id, g.user["id"],
            {"user_id": deletion["user_id"], "status": target_status}, g.request_id,
        )
        db.commit()
        flash("注销申请已批准，账户与作品已完成处置。" if decision == "approve" else "注销申请已拒绝，账户保持不变。", "success")
        return redirect(url_for("admin"))

    @app.post("/admin/posts/<post_id>/review")
    @roles_required("admin", "moderator")
    def review_post(post_id):
        post = query_db("SELECT * FROM posts WHERE id = ?", (post_id,), one=True)
        if not post:
            abort(404)
        decision = request.form.get("decision", "")
        target = {"approve": "approved", "reject": "rejected", "takedown": "taken_down", "restore": "approved"}.get(decision)
        if not target or post["status"] == target:
            flash("无效的审核状态变更。", "error")
            return redirect(url_for("admin"))
        reason = request.form.get("reason", "").strip() or ("符合平台内容规范。" if target == "approved" else "请根据平台规则修改后重新提交。")
        now = iso()
        db = get_db()
        approved_at = now if target == "approved" else post["approved_at"]
        db.execute("UPDATE posts SET status = ?, approved_at = ?, updated_at = ? WHERE id = ?", (target, approved_at, now, post_id))
        record_id = str(uuid.uuid4())
        db.execute(
            """INSERT INTO moderation_records
            (id, post_id, reviewer_id, from_status, to_status, decision, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (record_id, post_id, g.user["id"], post["status"], target, decision, reason, now),
        )
        log_audit("post.review", "post", post_id, g.user["id"], {"from": post["status"], "to": target, "reason": reason}, g.request_id)
        db.commit()
        flash(f"作品已更新为{STATUS_LABELS[target]}。", "success")
        return redirect(url_for("admin"))

    @app.post("/reports")
    @login_required
    def create_report():
        post_id = request.form.get("post_id", "")
        reason = request.form.get("reason", "").strip()
        if len(reason) < 5 or not query_db("SELECT id FROM posts WHERE id = ? AND status = 'approved'", (post_id,), one=True):
            flash("请提供有效作品和至少 5 个字符的举报理由。", "error")
            return redirect(request.referrer or url_for("index"))
        db = get_db()
        report_id = str(uuid.uuid4())
        db.execute("INSERT INTO reports (id, reporter_id, post_id, reason, created_at) VALUES (?, ?, ?, ?, ?)", (report_id, g.user["id"], post_id, reason, iso()))
        log_audit("report.create", "report", report_id, g.user["id"], {"post_id": post_id}, g.request_id)
        db.commit()
        flash("举报已提交，运营人员会尽快复核。", "success")
        return redirect(request.referrer or url_for("index"))

    @app.post("/appeals")
    @roles_required("creator", "admin")
    def create_appeal():
        post_id = request.form.get("post_id", "")
        content = request.form.get("content", "").strip()
        post = query_db("SELECT * FROM posts WHERE id = ? AND creator_id = ?", (post_id, g.user["id"]), one=True)
        if not post or post["status"] not in {"rejected", "taken_down"} or len(content) < 10:
            flash("请选择可申诉作品，并填写至少 10 个字符的说明。", "error")
            return redirect(url_for("dashboard"))
        moderation = query_db("SELECT id FROM moderation_records WHERE post_id = ? ORDER BY created_at DESC LIMIT 1", (post_id,), one=True)
        appeal_id = str(uuid.uuid4())
        db = get_db()
        db.execute(
            """INSERT INTO appeals (id, creator_id, post_id, moderation_record_id, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (appeal_id, g.user["id"], post_id, moderation["id"] if moderation else None, content, iso()),
        )
        log_audit("appeal.create", "appeal", appeal_id, g.user["id"], {"post_id": post_id}, g.request_id)
        db.commit()
        flash("申诉已提交，原审核记录会继续保留。", "success")
        return redirect(url_for("dashboard"))

    @app.post("/admin/reports/<report_id>/resolve")
    @roles_required("admin", "moderator", "operator")
    def resolve_report(report_id):
        status = "dismissed" if request.form.get("decision") == "dismiss" else "resolved"
        get_db().execute("UPDATE reports SET status = ?, handled_at = ? WHERE id = ?", (status, iso(), report_id))
        log_audit("report.resolve", "report", report_id, g.user["id"], {"status": status}, g.request_id)
        get_db().commit()
        flash("举报处理结果已保存。", "success")
        return redirect(url_for("admin"))

    @app.post("/admin/appeals/<appeal_id>/resolve")
    @roles_required("admin", "moderator", "operator")
    def resolve_appeal(appeal_id):
        status = "rejected" if request.form.get("decision") == "reject" else "resolved"
        resolution = request.form.get("resolution", "").strip() or "复核完成，处理结果已记录。"
        get_db().execute(
            "UPDATE appeals SET status = ?, resolution = ?, handled_by = ?, handled_at = ? WHERE id = ?",
            (status, resolution, g.user["id"], iso(), appeal_id),
        )
        log_audit("appeal.resolve", "appeal", appeal_id, g.user["id"], {"status": status}, g.request_id)
        get_db().commit()
        flash("申诉处理结果已保存。", "success")
        return redirect(url_for("admin"))

    @app.get("/api/v1/feed")
    @app.get("/api/v1/search")
    def feed_api():
        try:
            result = generate_feed(
                g.viewer_id,
                g.user["id"] if g.user else None,
                request.args.get("category", "").strip(),
                request.args.get("page_size", 12),
                request.args.get("cursor", ""),
                request.args.get("q", ""),
                request.args.get("mode", "recommended"),
            )
            return jsonify(result)
        except FeedError as exc:
            return jsonify({"error": {"code": "FEED_REQUEST_INVALID", "message": str(exc), "request_id": g.request_id}}), 400
        except (TypeError, ValueError):
            return jsonify({"error": {"code": "PAGE_SIZE_INVALID", "message": "分页参数不正确"}}), 400

    @app.post("/api/v1/events/impression")
    def impression_api():
        payload = request.get_json(silent=True) or {}
        feed_item_id = payload.get("feed_item_id")
        client_event_id = payload.get("client_event_id")
        try:
            uuid.UUID(str(client_event_id))
            visible_ms = int(payload.get("visible_ms", 0))
        except (ValueError, TypeError):
            return jsonify({"error": {"code": "EVENT_INVALID", "message": "事件字段不正确"}}), 400
        existing = query_db(
            "SELECT id, is_valid FROM impression_events WHERE viewer_session_id = ? AND client_event_id = ?",
            (g.viewer_id, str(client_event_id)), one=True,
        )
        if existing:
            return jsonify({"accepted": bool(existing["is_valid"]), "duplicate": True})
        item = query_db(
            """SELECT fi.*, fr.viewer_session_id, fr.created_at AS feed_created_at
            FROM feed_items fi JOIN feed_requests fr ON fr.id = fi.feed_request_id WHERE fi.id = ?""",
            (feed_item_id,), one=True,
        )
        _rule, config = published_rule()
        valid = bool(item) and visible_ms >= 1000
        reason = "valid"
        if not item:
            reason = "feed_item_not_found"
        elif item["viewer_session_id"] != g.viewer_id:
            valid, reason = False, "session_mismatch"
        elif visible_ms < 1000:
            reason = "visibility_too_short"
        else:
            age = (utcnow() - as_datetime(item["feed_created_at"])).total_seconds()
            if age > config["impression_window_seconds"]:
                valid, reason = False, "event_expired"
        if not item:
            return jsonify({"error": {"code": "FEED_ITEM_NOT_FOUND", "message": "推荐条目不存在"}}), 404
        prior_valid = query_db(
            "SELECT id FROM impression_events WHERE feed_item_id = ? AND is_valid = TRUE", (feed_item_id,), one=True,
        )
        if prior_valid:
            return jsonify({"accepted": valid, "duplicate": True, "reason_code": reason})
        now = utcnow()
        event_id = str(uuid.uuid4())
        db = get_db()
        db.execute(
            """INSERT INTO impression_events
            (id, feed_item_id, post_id, viewer_session_id, client_event_id, visible_ms,
             occurred_at, received_at, is_valid, reason_code)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id, feed_item_id, item["post_id"], g.viewer_id, str(client_event_id),
                visible_ms, iso(now), iso(now), valid, reason,
            ),
        )
        if valid:
            seen = query_db(
                """SELECT id FROM impression_events WHERE viewer_session_id = ? AND post_id = ?
                AND occurred_at::date = ?::date AND id <> ? AND is_valid = TRUE LIMIT 1""",
                (g.viewer_id, item["post_id"], now.date().isoformat(), event_id), one=True,
            )
            increment_daily_stats(item["post_id"], impression=True, unique=not bool(seen), when=now)
        db.commit()
        return jsonify({"accepted": valid, "duplicate": False})

    @app.get("/out/<post_id>")
    def outbound(post_id):
        post = query_db("SELECT * FROM posts WHERE id = ? AND status = 'approved'", (post_id,), one=True)
        if not post:
            abort(404)
        try:
            target = normalize_external_url(post["platform"], post["canonical_url"])
        except ValueError:
            abort(400, description="作品目标链接未通过安全校验")
        feed_item_id = request.args.get("fi")
        if feed_item_id:
            item = query_db(
                """SELECT fi.id FROM feed_items fi JOIN feed_requests fr ON fr.id = fi.feed_request_id
                WHERE fi.id = ? AND fi.post_id = ? AND fr.viewer_session_id = ?""",
                (feed_item_id, post_id, g.viewer_id), one=True,
            )
            if not item:
                abort(403)
        recent = query_db(
            """SELECT id, occurred_at FROM outbound_clicks WHERE post_id = ? AND viewer_session_id = ?
            ORDER BY occurred_at DESC LIMIT 1""",
            (post_id, g.viewer_id), one=True,
        )
        valid = True
        reason = "valid"
        if recent:
            elapsed = (utcnow() - as_datetime(recent["occurred_at"])).total_seconds()
            if elapsed < 2:
                valid, reason = False, "duplicate_window"
        get_db().execute(
            """INSERT INTO outbound_clicks
            (id, post_id, feed_item_id, viewer_session_id, occurred_at, is_valid, reason_code)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(uuid.uuid4()), post_id, feed_item_id, g.viewer_id, iso(), valid, reason),
        )
        if valid:
            increment_daily_stats(post_id, click=True)
        get_db().commit()
        return redirect(target, code=302)

    @app.get("/api/v1/visualization")
    def visualization_api():
        rows = query_db(
            """SELECT p.id, p.title, p.platform, p.approved_at, c.name AS category,
            cp.display_name AS creator, COALESCE(SUM(s.impressions),0) AS impressions,
            COALESCE(SUM(s.valid_outbound_clicks),0) AS clicks
            FROM posts p JOIN categories c ON c.id = p.category_id
            JOIN creator_profiles cp ON cp.user_id = p.creator_id
            LEFT JOIN post_stats_daily s ON s.post_id = p.id
            WHERE p.status = 'approved' GROUP BY p.id, c.name, cp.display_name ORDER BY impressions DESC"""
        )
        cutoff = utcnow() - timedelta(days=7)
        nodes = []
        for row in rows:
            nodes.append({
                "id": row["id"], "label": row["title"], "category": row["category"],
                "creator": row["creator"], "platform": row["platform"],
                "impressions": row["impressions"], "clicks": row["clicks"],
                "pool": "explore" if as_datetime(row["approved_at"]) >= cutoff else "main",
                "detail_url": f"/posts/{row['id']}",
            })
        links = []
        by_category = {}
        for node in nodes:
            by_category.setdefault(node["category"], []).append(node["id"])
        for group in by_category.values():
            for index in range(1, len(group)):
                links.append({"source": group[index - 1], "target": group[index]})
        return jsonify({"nodes": nodes, "links": links, "stats": dict(platform_stats())})

    @app.get("/api/v1/admin/metrics")
    @roles_required("admin", "moderator", "operator")
    def admin_metrics():
        return jsonify({"stats": dict(platform_stats()), "pending": query_db("SELECT COUNT(*) AS n FROM posts WHERE status = 'pending'", one=True)["n"]})

    @app.get("/health")
    def health():
        query_db("SELECT 1", one=True)
        return jsonify({"status": "ok", "service": "fairreach-flask", "database": "postgresql", "environment": app.config["APP_ENV"]})

    @app.errorhandler(429)
    def rate_limited(error):
        if request.endpoint == "forgot_password":
            response = forgot_password_response()
            response.headers.pop("Retry-After", None)
            return response
        message = getattr(error, "description", "操作过于频繁，请稍后重试。")
        if request.path.startswith("/api/"):
            response = jsonify({"error": {"code": "RATE_LIMITED", "message": message, "request_id": g.get("request_id")}})
        else:
            response = app.response_class(render_template("error.html", code=429, message=message))
        response.status_code = 429
        response.headers["Retry-After"] = "900"
        return response

    @app.errorhandler(400)
    def bad_request(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "BAD_REQUEST", "message": str(error.description), "request_id": g.get("request_id")}}), 400
        return render_template("error.html", code=400, message=getattr(error, "description", "请求不正确")), 400

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="当前账户没有执行此操作的权限"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="这个页面或作品不存在"), 404

    with app.app_context():
        if app.config["AUTO_INIT_DB"]:
            init_db()
    return app


app = create_app()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FairReach Flask development server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    app.run(host=args.host, port=args.port, debug=args.debug)
