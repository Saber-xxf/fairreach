import json
import math
import random
import uuid
from datetime import timedelta, timezone

from flask import current_app
from itsdangerous import BadSignature, URLSafeSerializer
from psycopg.types.json import Jsonb

from db import as_datetime, get_db, iso, parse_json, query_db, utcnow


class FeedError(ValueError):
    pass


def _serializer():
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="fairreach-feed-v1")


def published_rule():
    row = query_db(
        "SELECT * FROM rule_versions WHERE status = 'published' ORDER BY effective_at DESC LIMIT 1",
        one=True,
    )
    if not row:
        raise FeedError("推荐规则尚未发布")
    return row, parse_json(row["config_json"])


def _stats_map():
    rows = query_db(
        """SELECT post_id, SUM(impressions) AS impressions,
           SUM(valid_outbound_clicks) AS clicks
           FROM post_stats_daily GROUP BY post_id"""
    )
    return {row["post_id"]: {"impressions": row["impressions"] or 0, "clicks": row["clicks"] or 0} for row in rows}


def _candidate_rows(category_id=None, query_text="", excluded=()):
    where = ["p.status = 'approved'", "c.enabled = TRUE"]
    params = []
    if category_id:
        where.append("p.category_id = ?")
        params.append(category_id)
    if query_text:
        where.append(
            """(p.title LIKE ? OR p.description LIKE ? OR EXISTS (
                SELECT 1 FROM post_tags pt JOIN tags t ON t.id = pt.tag_id
                WHERE pt.post_id = p.id AND t.name LIKE ?
            ))"""
        )
        like = f"%{query_text}%"
        params.extend([like, like, like])
    if excluded:
        where.append(f"p.id NOT IN ({','.join('?' for _ in excluded)})")
        params.extend(excluded)
    return query_db(
        f"""SELECT p.*, cp.display_name, cp.verified_status, c.name AS category_name,
            c.slug AS category_slug
            FROM posts p
            JOIN creator_profiles cp ON cp.user_id = p.creator_id
            JOIN categories c ON c.id = p.category_id
            WHERE {' AND '.join(where)}""",
        tuple(params),
    )


def _tags_for(post_ids):
    if not post_ids:
        return {}
    rows = query_db(
        f"""SELECT pt.post_id, t.name FROM post_tags pt JOIN tags t ON t.id = pt.tag_id
        WHERE pt.post_id IN ({','.join('?' for _ in post_ids)}) ORDER BY t.name""",
        tuple(post_ids),
    )
    result = {post_id: [] for post_id in post_ids}
    for row in rows:
        result[row["post_id"]].append(row["name"])
    return result


def _score(row, stats, average_impressions, config, category_id, user_interests):
    impressions = stats["impressions"]
    clicks = stats["clicks"]
    prior_strength = config["prior_strength"]
    smoothed_ctr = (clicks + prior_strength * config["prior_ctr"]) / (impressions + prior_strength)
    quality = min(1.0, smoothed_ctr / 0.20)

    approved_at = as_datetime(row["approved_at"])
    age_days = max(0.0, (utcnow() - approved_at).total_seconds() / 86400)
    freshness = math.pow(0.5, age_days / config["freshness_half_life_days"])

    if category_id:
        relevance = 1.0
    else:
        relevance = 0.72 + 0.28 * user_interests.get(row["category_id"], 0.0)
    fairness_debt = min(1.0, max(0.0, (average_impressions - impressions) / (average_impressions + 1.0)))
    diversity = 1.0
    weights = config["weights"]
    breakdown = {
        "relevance": round(relevance, 4),
        "quality_feedback": round(quality, 4),
        "freshness": round(freshness, 4),
        "creator_diversity": diversity,
        "fairness_debt": round(fairness_debt, 4),
        "penalties": 0.0,
    }
    score = sum(weights[key] * breakdown[key] for key in weights)
    return score, breakdown


def _public_item(row, feed_item_id, pool, reason, tags):
    return {
        "feed_item_id": feed_item_id,
        "post": {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "platform": row["platform"],
            "cover_url": f"/cover/{row['id']}.svg",
            "detail_url": f"/posts/{row['id']}",
            "outbound_url": f"/out/{row['id']}?fi={feed_item_id}",
            "is_demo": bool(row["is_demo"]),
            "category": {"name": row["category_name"], "slug": row["category_slug"]},
            "creator": {"id": row["creator_id"], "display_name": row["display_name"]},
            "tags": tags.get(row["id"], []),
        },
        "pool": pool,
        "reason_code": reason,
    }


def generate_feed(viewer_id, user_id=None, category_slug="", page_size=12, cursor="", query_text="", mode="recommended"):
    page_size = max(1, min(20, int(page_size)))
    query_text = (query_text or "").strip()[:80]
    mode = mode if mode in {"recommended", "explore", "latest"} else "recommended"
    db = get_db()

    feed_key = str(uuid.uuid4())
    page_index = 0
    previous = None
    if cursor:
        try:
            payload = _serializer().loads(cursor)
        except BadSignature as exc:
            raise FeedError("推荐游标无效或已过期") from exc
        if payload.get("c", "") != category_slug or payload.get("q", "") != query_text or payload.get("m") != mode:
            raise FeedError("翻页条件与初始推荐不一致")
        feed_key = payload["f"]
        page_index = int(payload["p"])
        previous = query_db(
            """SELECT * FROM feed_requests WHERE feed_key = ? AND viewer_session_id = ?
            ORDER BY page_index DESC LIMIT 1""",
            (feed_key, viewer_id),
            one=True,
        )
        if not previous or page_index != previous["page_index"] + 1:
            raise FeedError("推荐分页状态无效，请重新加载")

    category = None
    if category_slug:
        category = query_db("SELECT * FROM categories WHERE slug = ? AND enabled = TRUE", (category_slug,), one=True)
        if not category:
            raise FeedError("分类不存在或已停用")
    category_id = category["id"] if category else (previous["category_id"] if previous else None)

    if previous:
        rule = query_db("SELECT * FROM rule_versions WHERE id = ?", (previous["rule_version_id"],), one=True)
        config = json.loads(rule["config_json"])
        seed = previous["seed"]
    else:
        rule, config = published_rule()
        seed = random.SystemRandom().randint(1, 2**63 - 1)

    excluded_rows = query_db(
        """SELECT fi.post_id FROM feed_items fi JOIN feed_requests fr ON fr.id = fi.feed_request_id
        WHERE fr.feed_key = ? AND fr.viewer_session_id = ?""",
        (feed_key, viewer_id),
    )
    excluded = tuple(row["post_id"] for row in excluded_rows)
    candidates = _candidate_rows(category_id, query_text, excluded)
    stats_map = _stats_map()
    average_impressions = (
        sum(stats_map.get(row["id"], {}).get("impressions", 0) for row in candidates) / len(candidates)
        if candidates else 0.0
    )
    interests = {}
    if user_id:
        interests = {row["category_id"]: row["weight"] for row in query_db("SELECT * FROM user_interests WHERE user_id = ?", (user_id,))}

    explore_before = utcnow() - timedelta(days=config["exploration_days"])
    scored = []
    for row in candidates:
        stats = stats_map.get(row["id"], {"impressions": 0, "clicks": 0})
        score, breakdown = _score(row, stats, average_impressions, config, category_id, interests)
        is_explore = as_datetime(row["approved_at"]) >= explore_before
        scored.append({"row": row, "score": score, "breakdown": breakdown, "explore": is_explore})

    if mode == "explore":
        scored = [entry for entry in scored if entry["explore"]]
        scored.sort(key=lambda entry: entry["score"], reverse=True)
        desired = scored[:page_size]
        alternates = scored[page_size:]
    elif mode == "latest":
        scored.sort(key=lambda entry: entry["row"]["approved_at"], reverse=True)
        desired = scored[:page_size]
        alternates = scored[page_size:]
    else:
        scored.sort(key=lambda entry: entry["score"], reverse=True)
        explore = [entry for entry in scored if entry["explore"]]
        main = [entry for entry in scored if entry not in explore]
        explore_target = round(page_size * config["exploration_ratio"])
        chosen_explore = explore[:explore_target]
        remaining = page_size - len(chosen_explore)
        chosen_main = main[:remaining]
        desired = chosen_explore + chosen_main
        desired_ids = {entry["row"]["id"] for entry in desired}
        alternates = [entry for entry in scored if entry["row"]["id"] not in desired_ids]

    selected = []
    deferred = []
    author_counts = {}
    for entry in desired + alternates:
        if len(selected) >= page_size:
            break
        creator_id = entry["row"]["creator_id"]
        if author_counts.get(creator_id, 0) >= config["author_cap"]:
            deferred.append(entry)
            continue
        selected.append(entry)
        author_counts[creator_id] = author_counts.get(creator_id, 0) + 1
    if len(selected) < page_size:
        for entry in deferred:
            if author_counts.get(entry["row"]["creator_id"], 0) >= config["author_cap"]:
                continue
            selected.append(entry)
            author_counts[entry["row"]["creator_id"]] = author_counts.get(entry["row"]["creator_id"], 0) + 1
            if len(selected) >= page_size:
                break
    random.Random(seed + page_index).shuffle(selected)

    request_id = str(uuid.uuid4())
    db.execute(
        """INSERT INTO feed_requests
        (id, feed_key, page_index, viewer_session_id, user_id, category_id,
         rule_version_id, seed, page_size, query_text, mode, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            request_id, feed_key, page_index, viewer_id, user_id, category_id,
            rule["id"], seed, page_size, query_text, mode, iso(),
        ),
    )
    tags = _tags_for([entry["row"]["id"] for entry in selected])
    items = []
    for position, entry in enumerate(selected):
        row = entry["row"]
        pool = "explore" if entry["explore"] else "main"
        reason = "NEW_IN_YOUR_CATEGORY" if pool == "explore" else ("LATEST_APPROVED" if mode == "latest" else "MATCHES_YOUR_INTEREST")
        item_id = str(uuid.uuid4())
        db.execute(
            """INSERT INTO feed_items
            (id, feed_request_id, post_id, position, pool, score_total,
             score_breakdown_json, reason_code, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item_id, request_id, row["id"], position, pool, entry["score"],
                Jsonb(entry["breakdown"]), reason, iso(),
            ),
        )
        items.append(_public_item(row, item_id, pool, reason, tags))
    db.commit()

    has_more = len(scored) > page_size
    next_cursor = ""
    if has_more and items:
        next_cursor = _serializer().dumps({"f": feed_key, "p": page_index + 1, "c": category_slug, "q": query_text, "m": mode})
    return {
        "items": items,
        "next_cursor": next_cursor,
        "rule_public_version": rule["version_key"],
        "feed_key": feed_key,
        "explore_count": sum(1 for item in items if item["pool"] == "explore"),
        "candidate_count": len(scored),
    }
