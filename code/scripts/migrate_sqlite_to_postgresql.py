"""One-off, read-only SQLite export into an empty, migrated PostgreSQL database."""
import argparse
import json
import os
import sqlite3
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
TABLES = [
    "users", "creator_profiles", "viewer_sessions", "categories", "tags", "posts",
    "post_tags", "user_interests", "rule_versions", "feed_requests", "feed_items",
    "impression_events", "outbound_clicks", "post_stats_daily", "moderation_records",
    "reports", "appeals", "audit_logs",
]
BOOLEAN_FIELDS = {"enabled", "is_demo", "is_valid"}
JSON_FIELDS = {"config_json", "score_breakdown_json", "metadata_json"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", default=str(ROOT / "instance" / "fairreach.db"))
    parser.add_argument("--yes", action="store_true", help="confirm writing to DATABASE_URL")
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit("请确认目标为空库，并添加 --yes；SQLite 源文件不会被修改。")
    source = Path(args.source).resolve()
    if not source.is_file():
        raise SystemExit(f"SQLite 文件不存在：{source}")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("请先设置 DATABASE_URL")

    sqlite_db = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    sqlite_db.row_factory = sqlite3.Row
    with psycopg.connect(database_url) as postgres:
        with postgres.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM users")
            if cursor.fetchone()[0]:
                raise SystemExit("目标 PostgreSQL 不是空库；为避免重复或覆盖，迁移已取消。")
            for table in TABLES:
                rows = sqlite_db.execute(f"SELECT * FROM {table}").fetchall()
                if not rows:
                    continue
                columns = rows[0].keys()
                statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                values = []
                for row in rows:
                    converted = []
                    for column in columns:
                        value = row[column]
                        if column in BOOLEAN_FIELDS and value is not None:
                            value = bool(value)
                        elif column in JSON_FIELDS and value is not None:
                            value = Jsonb(json.loads(value))
                        converted.append(value)
                    values.append(converted)
                cursor.executemany(statement, values)
                print(f"{table}: {len(rows)} rows")
        postgres.commit()
    sqlite_db.close()
    print("迁移完成；请保留 SQLite 源文件作为回滚备份。")


if __name__ == "__main__":
    main()
