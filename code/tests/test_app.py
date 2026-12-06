import json
import os
import unittest
import uuid

import psycopg
from psycopg import sql

from app import create_app
from db import CREATOR_ID, query_db


class FairReachTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_url = os.environ.get("FAIRREACH_TEST_ADMIN_URL", "postgresql://feng@127.0.0.1:5432/postgres")
        cls.database_name = "fairreach_test"
        cls.database_url = f"postgresql://feng@127.0.0.1:5432/{cls.database_name}"
        with psycopg.connect(cls.admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(cls.database_name)))
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.database_name)))

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(cls.database_name)))

    def setUp(self):
        with psycopg.connect(self.database_url, autocommit=True) as connection:
            connection.execute("DROP SCHEMA public CASCADE")
            connection.execute("CREATE SCHEMA public")
        self.app = create_app({
            "TESTING": True,
            "DATABASE_URL": self.database_url,
            "CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
            "SEED_DEMO_DATA": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.extensions["fairreach_db_pool"].close()

    def login(self, role="creator"):
        credentials = {
            "creator": ("creator@fairreach.local", "FairReach2026!"),
            "admin": ("admin@fairreach.local", "Admin2026!"),
        }[role]
        return self.client.post("/login", data={"email": credentials[0], "password": credentials[1]})

    def db_one(self, query, args=()):
        with self.app.app_context():
            return query_db(query, args, one=True)

    def test_public_pages_and_visualization(self):
        for path in ("/", "/fairness", "/login", "/register", "/health"):
            self.assertEqual(self.client.get(path).status_code, 200)
        response = self.client.get("/api/v1/visualization")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["nodes"]), 10)
        self.assertGreater(len(response.json["links"]), 0)
        self.assertEqual(self.client.get("/health").json["database"], "postgresql")

    def test_feed_only_returns_approved_and_records_decisions(self):
        response = self.client.get("/api/v1/feed?page_size=12")
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json["items"]), 0)
        self.assertGreaterEqual(response.json["explore_count"], 1)
        feed_item = response.json["items"][0]
        self.assertIn("feed_item_id", feed_item)
        decision = self.db_one(
            """SELECT fi.pool, fr.rule_version_id, fr.seed FROM feed_items fi
            JOIN feed_requests fr ON fr.id = fi.feed_request_id WHERE fi.id = ?""",
            (feed_item["feed_item_id"],),
        )
        self.assertIsNotNone(decision)
        titles = json.dumps(response.json, ensure_ascii=False)
        self.assertNotIn("待审核", titles)
        self.assertNotIn("拒绝示例", titles)

    def test_submission_review_and_feed_closed_loop(self):
        self.login("creator")
        response = self.client.post("/submit", data={
            "platform": "bilibili",
            "original_url": "https://www.bilibili.com/video/BVFAIRREACH01?utm_source=test",
            "title": "测试一件合格作品",
            "description": "这是一件用于验证投稿审核推荐完整流程的作品。",
            "category_id": self.db_one("SELECT id FROM categories WHERE slug = 'ai-tools'")["id"],
            "tags": "测试,AI工具",
            "rights_confirm": "yes",
        })
        self.assertEqual(response.status_code, 302)
        post = self.db_one("SELECT * FROM posts WHERE title = '测试一件合格作品'")
        self.assertEqual(post["status"], "pending")
        self.assertNotIn("utm_source", post["canonical_url"])
        self.assertEqual(self.client.get("/api/v1/feed?q=测试一件合格作品").json["items"], [])
        self.client.post("/logout")
        self.login("admin")
        response = self.client.post(f"/admin/posts/{post['id']}/review", data={"decision": "approve", "reason": "自动化测试审核通过"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.db_one("SELECT status FROM posts WHERE id = ?", (post["id"],))["status"], "approved")
        result = self.client.get("/api/v1/feed?q=测试一件合格作品")
        self.assertEqual(len(result.json["items"]), 1)
        self.assertEqual(result.json["items"][0]["pool"], "explore")
        self.assertEqual(self.db_one("SELECT COUNT(*) AS n FROM moderation_records WHERE post_id = ?", (post["id"],))["n"], 1)

    def test_impression_is_validated_and_idempotent(self):
        feed = self.client.get("/api/v1/feed").json
        item = feed["items"][0]
        post_id = item["post"]["id"]
        before = self.db_one("SELECT SUM(impressions) AS n FROM post_stats_daily WHERE post_id = ?", (post_id,))["n"]
        event_id = str(uuid.uuid4())
        payload = {"feed_item_id": item["feed_item_id"], "client_event_id": event_id, "visible_ms": 1200}
        first = self.client.post("/api/v1/events/impression", json=payload)
        second = self.client.post("/api/v1/events/impression", json=payload)
        self.assertTrue(first.json["accepted"])
        self.assertTrue(second.json["duplicate"])
        after = self.db_one("SELECT SUM(impressions) AS n FROM post_stats_daily WHERE post_id = ?", (post_id,))["n"]
        self.assertEqual(after - before, 1)
        short = self.client.post("/api/v1/events/impression", json={**payload, "client_event_id": str(uuid.uuid4()), "visible_ms": 100})
        self.assertFalse(short.json["accepted"])

    def test_outbound_uses_database_target_and_deduplicates(self):
        feed = self.client.get("/api/v1/feed").json
        item = feed["items"][0]
        response = self.client.get(item["post"]["outbound_url"], follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].startswith("https://"))
        self.assertNotIn("example.com", response.headers["Location"])
        second = self.client.get(item["post"]["outbound_url"], follow_redirects=False)
        self.assertEqual(second.status_code, 302)
        clicks = self.db_one("SELECT COUNT(*) FILTER (WHERE is_valid) AS valid, COUNT(*) AS total FROM outbound_clicks WHERE post_id = ?", (item["post"]["id"],))
        self.assertEqual(clicks["total"], 2)
        self.assertEqual(clicks["valid"], 1)

    def test_permissions_reports_and_appeals(self):
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 302)
        self.login("creator")
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        rejected = self.db_one("SELECT id FROM posts WHERE creator_id = ? AND status = 'rejected'", (CREATOR_ID,))
        appeal = self.client.post("/appeals", data={"post_id": rejected["id"], "content": "我已移除无法核验的承诺，请重新审核。"})
        self.assertEqual(appeal.status_code, 302)
        self.assertEqual(self.db_one("SELECT COUNT(*) AS n FROM appeals WHERE post_id = ?", (rejected["id"],))["n"], 1)

    def test_password_reset_invalidates_sessions_and_token(self):
        old_session = self.app.test_client()
        old_session.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        response = self.client.post("/forgot-password", data={"email": "creator@fairreach.local"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self.app.extensions["mail_outbox"]), 1)
        reset_url = self.app.extensions["mail_outbox"][0]["reset_url"]
        reset_path = reset_url.split("http://localhost", 1)[1]
        self.assertEqual(self.client.get(reset_path).status_code, 200)
        response = self.client.post(reset_path, data={
            "password": "Replacement2026!", "password_confirm": "Replacement2026!",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(old_session.get("/settings").status_code, 302)
        reused = self.client.get(reset_path)
        self.assertEqual(reused.status_code, 400)
        old_login = self.app.test_client()
        old_login.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        self.assertEqual(old_login.get("/settings").status_code, 302)
        new_login = self.app.test_client()
        new_login.post("/login", data={"email": "creator@fairreach.local", "password": "Replacement2026!"})
        self.assertEqual(new_login.get("/settings").status_code, 200)

    def test_profile_update_and_deletion_cancellation(self):
        self.login("creator")
        response = self.client.post("/settings", data={"display_name": "新的公开昵称", "bio": "更新后的研究简介。"})
        self.assertEqual(response.status_code, 302)
        profile = self.db_one("SELECT * FROM creator_profiles WHERE user_id = ?", (CREATOR_ID,))
        self.assertEqual(profile["display_name"], "新的公开昵称")
        self.assertEqual(profile["bio"], "更新后的研究简介。")
        self.client.post("/settings/deletion-request", data={"reason": "暂时不再发布作品。"})
        deletion = self.db_one("SELECT * FROM account_deletion_requests WHERE user_id = ? AND status = 'pending'", (CREATOR_ID,))
        self.assertIsNotNone(deletion)
        self.client.post("/settings/deletion-request/cancel")
        self.assertEqual(self.db_one("SELECT status FROM account_deletion_requests WHERE id = ?", (deletion["id"],))["status"], "cancelled")
        self.assertEqual(self.client.get("/settings").status_code, 200)

    def test_account_deletion_requires_admin_and_removes_public_content(self):
        old_session = self.app.test_client()
        old_session.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        self.login("creator")
        self.client.post("/settings/deletion-request", data={"reason": "希望停止公开创作。"})
        deletion = self.db_one("SELECT * FROM account_deletion_requests WHERE user_id = ? AND status = 'pending'", (CREATOR_ID,))
        response = self.client.post(f"/admin/deletion-requests/{deletion['id']}/resolve", data={"decision": "approve"})
        self.assertEqual(response.status_code, 403)
        self.client.post("/logout")
        self.login("admin")
        response = self.client.post(f"/admin/deletion-requests/{deletion['id']}/resolve", data={"decision": "approve"})
        self.assertEqual(response.status_code, 302)
        user = self.db_one("SELECT * FROM users WHERE id = ?", (CREATOR_ID,))
        self.assertEqual(user["status"], "deleted")
        self.assertTrue(user["email"].endswith("@deleted.invalid"))
        self.assertEqual(self.db_one("SELECT display_name, bio FROM creator_profiles WHERE user_id = ?", (CREATOR_ID,)), {"display_name": "已注销创作者", "bio": ""})
        self.assertEqual(self.db_one("SELECT COUNT(*) AS n FROM posts WHERE creator_id = ? AND status <> 'taken_down'", (CREATOR_ID,))["n"], 0)
        self.assertGreater(self.db_one("SELECT COUNT(*) AS n FROM moderation_records WHERE reviewer_id IS NOT NULL AND decision = 'account_deletion'")["n"], 0)
        self.assertEqual(old_session.get("/settings").status_code, 302)
        deleted_login = self.app.test_client()
        deleted_login.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        self.assertEqual(deleted_login.get("/settings").status_code, 302)
        feed = self.client.get("/api/v1/feed?page_size=50").json["items"]
        deleted_title = self.db_one("SELECT title FROM posts WHERE creator_id = ? AND is_demo = TRUE LIMIT 1", (CREATOR_ID,))["title"]
        self.assertNotIn(deleted_title, json.dumps(feed, ensure_ascii=False))

    def test_login_rate_limit_counts_failed_attempts(self):
        credentials = {"email": "creator@fairreach.local", "password": "Incorrect2026!"}
        for _ in range(5):
            self.assertEqual(self.client.post("/login", data=credentials).status_code, 200)
        blocked = self.client.post("/login", data=credentials)
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("登录失败次数过多", blocked.get_data(as_text=True))
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)
        correct = self.client.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        self.assertEqual(correct.status_code, 429)

    def test_forgot_password_limit_is_silent_and_stops_email(self):
        normal = None
        for _ in range(3):
            normal = self.client.post("/forgot-password", data={"email": "creator@fairreach.local"})
            self.assertEqual(normal.status_code, 302)
        self.assertEqual(len(self.app.extensions["mail_outbox"]), 3)
        blocked = self.client.post("/forgot-password", data={"email": "creator@fairreach.local"})
        self.assertEqual(blocked.status_code, normal.status_code)
        self.assertEqual(blocked.headers["Location"], normal.headers["Location"])
        self.assertEqual(len(self.app.extensions["mail_outbox"]), 3)
        self.assertEqual(self.db_one("SELECT COUNT(*) AS n FROM email_tokens")["n"], 3)
        self.assertFalse(any(key.startswith("RateLimit-") for key, _value in blocked.headers))
        self.assertNotIn("Retry-After", blocked.headers)
        page = self.client.get("/forgot-password").get_data(as_text=True)
        self.assertIn("如果该邮箱对应有效账户", page)

    def test_reset_submission_rate_limit_preserves_unused_token(self):
        self.client.post("/forgot-password", data={"email": "creator@fairreach.local"})
        reset_url = self.app.extensions["mail_outbox"][0]["reset_url"]
        reset_path = reset_url.split("http://localhost", 1)[1]
        payload = {"password": "short", "password_confirm": "short"}
        for _ in range(5):
            self.assertEqual(self.client.post(reset_path, data=payload).status_code, 200)
        self.assertEqual(self.client.post(reset_path, data=payload).status_code, 429)
        self.assertIsNone(self.db_one("SELECT used_at FROM email_tokens")["used_at"])

    def test_csrf_is_enforced_when_enabled(self):
        self.app.config["CSRF_ENABLED"] = True
        response = self.client.post("/login", data={"email": "creator@fairreach.local", "password": "FairReach2026!"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
