import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import click
import psycopg
from flask import current_app, g
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb, set_json_loads
from psycopg_pool import ConnectionPool
from werkzeug.security import generate_password_hash


UTC = timezone.utc
SHANGHAI = ZoneInfo("Asia/Shanghai")
CREATOR_ID = "00000000-0000-4000-8000-000000000001"
ADMIN_ID = "00000000-0000-4000-8000-000000000002"
SECOND_CREATOR_ID = "00000000-0000-4000-8000-000000000003"
MIGRATIONS = ("001_initial", "002_account_lifecycle")


def utcnow():
    return datetime.now(UTC)


def iso(value=None):
    value = value or utcnow()
    return value.astimezone(UTC).isoformat(timespec="milliseconds")


def as_datetime(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def parse_json(value):
    return value if isinstance(value, (dict, list)) else json.loads(value)


def business_date(value=None):
    value = value or utcnow()
    return value.astimezone(SHANGHAI).date().isoformat()


def stable_id(namespace, name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"fairreach:{namespace}:{name}"))


def _normalize(value):
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _row(cursor, row):
    if row is None:
        return None
    return {key: _normalize(value) for key, value in row.items()}


class Database:
    """Small request-scoped adapter over a pooled psycopg connection."""

    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, params=None):
        cursor = self.connection.cursor()
        # Existing SQL uses DB-API qmark style; no query literals contain '?'.
        cursor.execute(query.replace("?", "%s"), params)
        return cursor

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()


def _configure_connection(connection):
    set_json_loads(lambda value: value.decode() if isinstance(value, bytes) else value, context=connection)


def init_app(app):
    database_url = app.config["DATABASE_URL"]
    if not database_url or not database_url.startswith(("postgresql://", "postgres://")):
        raise RuntimeError("DATABASE_URL 必须是有效的 PostgreSQL 连接串")
    pool = ConnectionPool(
        database_url,
        connection_class=psycopg.Connection,
        min_size=app.config["DB_POOL_MIN_SIZE"],
        max_size=app.config["DB_POOL_MAX_SIZE"],
        timeout=app.config["DB_POOL_TIMEOUT"],
        max_lifetime=1800,
        max_idle=300,
        kwargs={"row_factory": dict_row, "autocommit": False},
        configure=_configure_connection,
        open=True,
        name="fairreach",
    )
    app.extensions["fairreach_db_pool"] = pool
    app.teardown_appcontext(close_db)

    @app.cli.command("db-upgrade")
    def db_upgrade():
        """Apply pending PostgreSQL migrations without seeding demo data."""
        applied = init_db(seed=False)
        click.echo(f"PostgreSQL migrations applied: {', '.join(applied) or 'none'}")


def get_db():
    if "db" not in g:
        g.db = Database(current_app.extensions["fairreach_db_pool"].getconn())
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.rollback()
        current_app.extensions["fairreach_db_pool"].putconn(db.connection)


def init_db(seed=None):
    db = get_db()
    db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
    )""")
    applied_versions = []
    for version in MIGRATIONS:
        applied = db.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (version,)).fetchone()
        if applied:
            continue
        schema_path = Path(current_app.root_path) / "migrations" / f"{version}.sql"
        db.execute(schema_path.read_text(encoding="utf-8"))
        db.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
        applied_versions.append(version)
    should_seed = current_app.config["SEED_DEMO_DATA"] if seed is None else seed
    if should_seed and db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0:
        seed_db(db)
    db.commit()
    return applied_versions


def query_db(query, args=(), one=False):
    cursor = get_db().execute(query, args)
    rows = [_row(cursor, row) for row in cursor.fetchall()]
    cursor.close()
    return (rows[0] if rows else None) if one else rows


def log_audit(action, entity_type, entity_id=None, actor_id=None, metadata=None, request_id=None):
    get_db().execute(
        """INSERT INTO audit_logs
        (id, actor_id, action, entity_type, entity_id, request_id, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            str(uuid.uuid4()), actor_id, action, entity_type,
            str(entity_id) if entity_id else None, request_id,
            Jsonb(metadata or {}), iso(),
        ),
    )


def increment_daily_stats(post_id, *, impression=False, unique=False, click=False, when=None):
    day = business_date(when)
    get_db().execute(
        """INSERT INTO post_stats_daily
        (post_id, date, impressions, unique_impressions, outbound_clicks,
         valid_outbound_clicks, aggregated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(post_id, date) DO UPDATE SET
          impressions = post_stats_daily.impressions + excluded.impressions,
          unique_impressions = post_stats_daily.unique_impressions + excluded.unique_impressions,
          outbound_clicks = post_stats_daily.outbound_clicks + excluded.outbound_clicks,
          valid_outbound_clicks = post_stats_daily.valid_outbound_clicks + excluded.valid_outbound_clicks,
          aggregated_at = excluded.aggregated_at""",
        (post_id, day, int(impression), int(unique), int(click), int(click), iso()),
    )


def seed_db(db):
    now = utcnow()
    created = iso(now)
    categories = [
        ("ai-tools", "AI 工具", 10),
        ("practical-tutorials", "实用教程", 20),
        ("data-skills", "数据技能", 30),
        ("creative-lab", "创作实验", 40),
    ]
    for slug, name, order in categories:
        db.execute(
            "INSERT INTO categories (id, name, slug, enabled, sort_order, created_at) VALUES (?, ?, ?, TRUE, ?, ?)",
            (stable_id("category", slug), name, slug, order, created),
        )

    users = [
        (CREATOR_ID, "creator@fairreach.local", "FairReach2026!", "creator", "林小满", "专注 AI 工具与知识工作流的演示创作者。"),
        (ADMIN_ID, "admin@fairreach.local", "Admin2026!", "admin", "共荐运营台", "平台审核与公平策略演示账户。"),
        (SECOND_CREATOR_ID, "studio@fairreach.local", "Studio2026!", "creator", "远洲实验室", "用清晰的可视化解释新技术。"),
    ]
    for user_id, email, password, role, display_name, bio in users:
        db.execute(
            "INSERT INTO users (id, email, password_hash, role, status, created_at) VALUES (?, ?, ?, ?, 'active', ?)",
            (user_id, email, generate_password_hash(password), role, created),
        )
        db.execute(
            """INSERT INTO creator_profiles
            (user_id, display_name, bio, verified_status, updated_at)
            VALUES (?, ?, ?, 'verified', ?)""",
            (user_id, display_name, bio, created),
        )

    demo_posts = [
        ("零基础搭建本地 AI 知识库", "ai-tools", CREATOR_ID, "bilibili", 1, 320, 31, "AI工具,知识管理", "从资料整理、向量检索到本地问答，用一条清晰路径完成自己的知识库。"),
        ("用自动化工作流整理文献", "practical-tutorials", CREATOR_ID, "xiaohongshu", 2, 280, 26, "自动化,文献管理", "把重复的资料收集和摘要整理串成可复用工作流，保留人工核验环节。"),
        ("提示词不是魔法：结构化表达入门", "practical-tutorials", SECOND_CREATOR_ID, "bilibili", 3, 410, 45, "提示词,入门教程", "用目标、上下文、约束和输出格式四步法，让模型输出更稳定。"),
        ("一张图看懂 embeddings", "data-skills", SECOND_CREATOR_ID, "douyin", 4, 530, 58, "向量检索,数据可视化", "用可视化和生活化例子理解文本如何转化为可比较的向量。"),
        ("开源模型本地部署检查清单", "ai-tools", CREATOR_ID, "bilibili", 6, 240, 20, "开源模型,本地部署", "从显存、量化到数据边界，部署前先检查这八件事。"),
        ("把会议纪要变成行动清单", "practical-tutorials", SECOND_CREATOR_ID, "xiaohongshu", 9, 680, 74, "效率工具,工作流", "不追求漂亮摘要，直接提取负责人、截止日期和待确认风险。"),
        ("小数据也能做出可读图表", "data-skills", SECOND_CREATOR_ID, "bilibili", 12, 760, 91, "数据可视化,图表设计", "从问题出发选择图形，避免为了炫酷牺牲信息表达。"),
        ("AI 辅助视频脚本的三种结构", "creative-lab", CREATOR_ID, "douyin", 15, 620, 53, "视频创作,AI辅助", "对比教程、叙事和实验三种脚本结构，让 AI 成为协作者而非替身。"),
        ("如何核验 AI 给出的资料来源", "ai-tools", SECOND_CREATOR_ID, "bilibili", 20, 920, 112, "事实核验,信息素养", "建立来源回读、交叉验证和不确定性标注的基本习惯。"),
        ("用表格搭建个人研究仪表盘", "data-skills", CREATOR_ID, "xiaohongshu", 28, 880, 83, "研究工作流,仪表盘", "用简单表格追踪文献、实验和待办，不依赖复杂系统。"),
        ("多模态工具教学视频待审核", "creative-lab", CREATOR_ID, "bilibili", 0, 0, 0, "多模态,教程", "一条用于演示平台审核闭环的投稿。", "pending"),
        ("夸大效果投稿的拒绝示例", "ai-tools", CREATOR_ID, "douyin", 1, 0, 0, "示例", "用于演示拒绝原因与创作者申诉流程。", "rejected"),
    ]

    for index, item in enumerate(demo_posts, start=1):
        title, category, creator, platform, age, impressions, clicks, tag_names, description = item[:9]
        status = item[9] if len(item) > 9 else "approved"
        post_id = stable_id("post", str(index))
        category_id = stable_id("category", category)
        host = {"bilibili": "www.bilibili.com", "xiaohongshu": "www.xiaohongshu.com", "douyin": "www.douyin.com"}[platform]
        url = f"https://{host}/?fairreach_demo={index:02d}"
        timestamp = iso(now - timedelta(days=age))
        approved_at = timestamp if status == "approved" else None
        db.execute(
            """INSERT INTO posts
            (id, creator_id, platform, original_url, canonical_url, title, description,
             category_id, status, published_at, approved_at, created_at, updated_at, is_demo)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE)""",
            (post_id, creator, platform, url, url, title, description, category_id, status, timestamp, approved_at, timestamp, timestamp),
        )
        for tag_name in [part.strip() for part in tag_names.split(",") if part.strip()]:
            tag_id = stable_id("tag", tag_name)
            db.execute("INSERT INTO tags (id, name, slug) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (tag_id, tag_name, tag_name))
            db.execute("INSERT INTO post_tags (post_id, tag_id) VALUES (?, ?)", (post_id, tag_id))
        if status == "approved" and impressions:
            for day_offset in range(7):
                day = (now - timedelta(days=day_offset)).astimezone(SHANGHAI).date().isoformat()
                day_impressions = max(1, round(impressions * (1 + (6 - day_offset) * 0.035) / 7))
                day_clicks = max(0, round(clicks * (1 + (day_offset % 3) * 0.04) / 7))
                db.execute(
                    """INSERT INTO post_stats_daily
                    (post_id, date, impressions, unique_impressions, outbound_clicks, valid_outbound_clicks, aggregated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (post_id, day, day_impressions, round(day_impressions * 0.74), day_clicks, day_clicks, created),
                )

    pending = db.execute("SELECT id FROM posts WHERE status = 'rejected'").fetchone()
    db.execute(
        """INSERT INTO moderation_records
        (id, post_id, reviewer_id, from_status, to_status, decision, reason, created_at)
        VALUES (?, ?, ?, 'pending', 'rejected', 'reject', ?, ?)""",
        (str(uuid.uuid4()), pending["id"], ADMIN_ID, "标题存在无法核验的效果承诺，请修改后重新投稿。", created),
    )
    config = {
        "weights": {"relevance": 0.40, "quality_feedback": 0.20, "freshness": 0.15, "creator_diversity": 0.15, "fairness_debt": 0.10},
        "exploration_ratio": 0.20,
        "exploration_days": 7,
        "author_cap": 2,
        "freshness_half_life_days": 14,
        "prior_strength": 20,
        "prior_ctr": 0.08,
        "impression_window_seconds": 1800,
    }
    canonical_config = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    db.execute(
        """INSERT INTO rule_versions
        (id, version_key, status, config_json, config_hash, created_by, published_at, effective_at, created_at)
        VALUES (?, 'feed-v1.0', 'published', ?, ?, ?, ?, ?, ?)""",
        (stable_id("rule", "feed-v1.0"), Jsonb(config), hashlib.sha256(canonical_config.encode()).hexdigest(), ADMIN_ID, created, created, created),
    )
    db.execute(
        """INSERT INTO audit_logs
        (id, actor_id, action, entity_type, entity_id, request_id, metadata_json, created_at)
        VALUES (?, ?, 'rule.publish', 'rule_version', ?, 'seed', ?, ?)""",
        (str(uuid.uuid4()), ADMIN_ID, stable_id("rule", "feed-v1.0"), Jsonb({"version": "feed-v1.0", "source": "demo_seed"}), created),
    )
