# 共荐（FairReach）MVP 技术架构设计

> **文档版本**：v1.0  
> **编制日期**：2026-12-03  
> **适用阶段**：P0 开发、封闭测试与小规模试运营  
> **上游文档**：`公平流量推荐平台_初步计划书_v1.0.md`  
> **架构结论**：采用 Vue 3 + FastAPI + PostgreSQL 的模块化单体，不采用微服务和区块链；用规则版本、推荐决策日志、事件校验、聚合统计和审计导出实现可解释、可复核的本站流量分配。

---

## 1. 文档目标与系统边界

### 1.1 建设目标

首版需要完成以下闭环：

1. 创作者注册并维护公开主页；
2. 创作者主动提交第三方平台作品链接、标题、简介、标签和经授权封面；
3. 运营人员完成审核、拒绝、下架、举报和申诉处理；
4. 消费者按分类、标签和关键词发现作品；
5. 推荐服务按公开原则混排主推荐池和新人探索池；
6. 系统记录本站卡片展示和有效站外跳转；
7. 创作者查看本站统计，运营者复核推荐规则与曝光分布；
8. 管理员的重要操作可追溯，推荐规则变更有版本记录。

### 1.2 明确不做的事情

MVP 不包含：

- 决定或承诺第三方平台的播放、关注、点赞、成交等效果；
- 批量爬取、搬运或存储第三方视频；
- 自动跨平台发布、账号密码托管；
- 独立 App、小程序和完整视频播放器；
- 广告竞价、点击换曝光、互点任务或代币激励；
- 深度学习推荐、独立推荐微服务、Kafka、Spark；
- 区块链、智能合约、NFT、Token 或链上用户行为存储。

### 1.3 可信性的边界

本站能够证明的是：某条记录在系统中存在、其后续变更是否可追溯，以及记录是否符合本站统计规则。

本站不能仅凭自身事件证明：

- 访问者一定是真实自然人；
- 一次外链点击一定在原平台形成有效播放；
- 投稿者一定拥有作品版权；
- 推荐结果对所有创作者绝对平均或绝对公平。

因此，产品文案统一使用“可解释、可审计、可申诉”“有效展示”“本站跳转”，不使用“绝对公平”“全网真实播放”“区块链保证真实”等表述。

---

## 2. 架构决策

| 决策 | MVP 选择 | 原因 |
|---|---|---|
| 应用形态 | 移动端优先的响应式 Web/H5 | 降低安装和分发成本，最快验证需求 |
| 后端形态 | FastAPI 模块化单体 | 业务规模小，避免分布式事务和运维复杂度 |
| 数据库 | PostgreSQL 16 | 事务、唯一约束、JSONB、聚合和索引能力满足首版需求 |
| 推荐方式 | 硬过滤 + 两池混排 + 可解释规则排序 + 多样性重排 | 数据量小，规则结果便于测试和申诉复核 |
| 后台任务 | PostgreSQL 任务表 + `FOR UPDATE SKIP LOCKED` | 不额外引入消息队列，保证任务至少一次执行 |
| 缓存 | 首版可不部署 Redis | 数据量和并发较低；优先使用 SQL 索引和 HTTP 缓存 |
| 文件存储 | 云对象存储 | 存放授权封面、头像、备份与审计导出 |
| 搜索 | 分类/标签过滤 + PostgreSQL 关键词检索 | 作品数量少，不建设独立搜索集群 |
| 部署 | 单台云服务器 + Docker Compose + Nginx | 符合起步预算，组件少、易备份和恢复 |
| 审计 | 追加式日志 + 规则版本 + 每日完整性摘要 + 独立备份 | 满足当前单一运营方的可追溯需求 |
| 区块链 | 不采用 | 无法验证真实访问、版权或站外效果，且增加成本 |

---

## 3. 总体逻辑架构

```mermaid
flowchart TD
    C[创作者 H5] --> N[Nginx / HTTPS]
    U[消费者 H5] --> N
    A[运营后台] --> N

    N --> FE[Vue 3 静态站点]
    N --> API[FastAPI 模块化单体]

    subgraph APP_MODULES[应用内部模块]
        AUTH[账户与权限]
        POST[投稿与创作者主页]
        MOD[审核 / 举报 / 申诉]
        FEED[推荐 / 搜索 / 规则版本]
        EVENT[展示 / 点击 / 基础风控]
        STAT[统计聚合 / 创作者数据台]
        AUDIT[管理操作审计]
        JOB[PostgreSQL 后台任务]
    end

    API --> DB[(PostgreSQL)]
    API --> OSS[(对象存储)]
    API --> MAIL[邮件服务]
    EVENT --> OUT[安全跳转模块]
    OUT --> EXT[抖音 / 小红书 / B站原作品]
    API --> OBS[日志 / 指标 / 告警]
```

### 3.1 部署单元

首版只有以下部署单元：

1. `frontend`：Vue 3 构建后的静态文件，由 Nginx 提供；
2. `backend`：FastAPI API、推荐逻辑和后台任务进程；
3. `postgres`：业务数据、事件数据、规则版本和任务队列；
4. `nginx`：HTTPS、反向代理、安全响应头和静态缓存；
5. `object storage`：封面、头像、数据库备份、审计导出。

推荐、审核、统计均为后端内部模块，不单独部署服务。

### 3.2 建议代码结构

```text
fairreach/
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   ├── components/
│   │   ├── views/
│   │   ├── stores/
│   │   └── router/
│   └── tests/
├── backend/
│   ├── app/
│   │   ├── api/v1/
│   │   ├── core/              # 配置、安全、日志、异常
│   │   ├── models/            # SQLAlchemy 模型
│   │   ├── schemas/           # Pydantic 请求与响应
│   │   ├── services/
│   │   │   ├── auth/
│   │   │   ├── posts/
│   │   │   ├── moderation/
│   │   │   ├── feed/
│   │   │   ├── events/
│   │   │   ├── stats/
│   │   │   └── audit/
│   │   ├── workers/
│   │   └── main.py
│   ├── migrations/
│   └── tests/
├── ops/
│   ├── nginx/
│   ├── docker-compose.yml
│   └── backup/
└── docs/
```

模块之间通过 Python 服务接口调用，不直接绕过服务层修改其他模块的核心状态。

---

## 4. 核心业务流程

### 4.1 投稿与审核

```text
创作者提交作品
  → 校验登录状态、创作者权限和字段长度
  → 按来源平台解析并规范化 URL
  → 校验来源平台及域名白名单
  → 检查同一创作者下的重复作品
  → 校验并重新编码封面
  → posts.status = pending
  → 运营人员审核
      ├─ rejected：记录理由，不进入任何公开候选池
      └─ approved：记录 approved_at，可进入推荐和搜索
```

补充规则：

- 只有 `approved` 且未下架的作品可进入公开推荐；
- 作品被下架后，历史统计保留，但不再产生新的公开推荐；
- 同一原链接被多人投稿时，不自动判断版权归属，进入人工处理；
- 修改原链接、标题、分类等关键字段后，按运营规则决定是否重新审核；
- 首版不自动访问投稿 URL 抓取标题或封面。

### 4.2 推荐请求

```text
GET /api/v1/feed?category=ai&page_size=20
  → 获取或创建匿名/登录会话
  → 读取用户主动兴趣、屏蔽设置及当前分类
  → 固定本次 feed_key 使用的 rule_version 和随机种子
  → 查询合格候选作品
  → 排除本 feed_key 已返回的作品及用户明确屏蔽内容
  → 主推荐池和新人探索池分别排序
  → 按探索比例混排，并执行作者限频和多样性重排
  → 写入 feed_requests 和 feed_items
  → 返回作品卡片、pool、reason_code、feed_item_id 和下一页游标
  → 卡片达到可见条件后上报展示候选事件
```

分页使用签名游标，游标至少关联 `feed_key`、下一页序号和过期时间。同一 `feed_key` 使用同一规则版本和随机种子，避免翻页时策略变化或重复返回。

### 4.3 展示事件

浏览器使用 `IntersectionObserver` 检测卡片是否达到“可视区域至少 50% 且连续停留至少 1 秒”。客户端条件只是事件候选条件，不能单独证明真实曝光。

服务端依次校验：

1. `feed_item_id` 是否存在；
2. 事件会话是否与原推荐请求会话一致；
3. 事件是否超出允许上报时间窗；
4. `client_event_id` 是否已经处理；
5. 当前账户、会话或来源是否触发限流和异常规则；
6. 同一 `feed_item_id` 是否已经存在有效展示。

处理结果：

- 合法事件写入 `impression_events`，`is_valid = true`；
- 重复请求返回首次处理结果，不重复计数；
- 异常事件按配置记录无效原因或仅计入风控聚合；
- 原始事件与每日聚合分离，创作者数据台读取聚合结果。

### 4.4 安全站外跳转

```text
用户点击“去原平台观看”
  → GET /out/{post_id}?fi={feed_item_id}
  → 服务端根据 post_id 查询数据库中的 canonical_url
  → 检查作品状态、目标协议、平台及精确域名白名单
  → 校验会话、频控和点击去重窗口
  → 写入 outbound_clicks
  → 返回 HTTP 302 Location: canonical_url
```

安全约束：

- 接口**不得接收**任意 `target_url` 参数；
- 目标 URL 只能从数据库读取，不以客户端传入值作为跳转目标；
- 只允许 `https`，拒绝用户信息段、IP 主机、非标准端口和未登记域名；
- 域名比较基于解析后的主机名，不使用简单的字符串包含判断；
- 首版不跟随投稿链接重定向，不服务端抓取目标内容；
- 跳转响应使用安全 Referrer 策略，具体是否隐藏来源由产品与隐私政策确认。

### 4.5 审核、举报与申诉

状态流转建议：

```text
pending → approved → taken_down
   └────→ rejected

taken_down → approved    # 仅允许有权限的复核人员执行
rejected   → pending     # 创作者修改后重新提交
```

举报不自动等于违规。只有达到明确规则或经人工处理后，才改变作品状态。每次状态变化写入 `moderation_records`，管理员操作同时写入 `audit_logs`。申诉与原审核记录关联，但不能覆盖原记录。

---

## 5. 推荐与公平探索设计

### 5.1 候选资格

作品必须同时满足：

1. `posts.status = approved`；
2. 属于当前分类，或与用户主动兴趣匹配；
3. 未被当前用户屏蔽；
4. 未超过同一作者的单页和短时展示限制；
5. 未处于已确认的作弊、侵权或欺诈处置状态；
6. 符合内容分级和运营配置；
7. 当前 `feed_key` 尚未返回过该作品。

风控命中可以作为候选过滤条件，但公开推荐理由只返回粗粒度原因，避免泄露检测阈值。

### 5.2 主推荐池与新人探索池

默认实验配置：

- 主推荐位：80%；
- 新人探索位：20%；
- 新作品探索窗口：审核通过后 7 天；
- 单页同一作者作品上限：2 件；
- 单页默认大小：20，最大允许值：50。

这些值全部存入 `rule_versions.config`，不得在代码中散落硬编码。

执行规则：

1. 每页根据 `page_size × exploration_ratio` 计算探索位目标数；
2. 探索候选不足时，空出的探索位由主推荐池回填；
3. 主推荐候选不足时，可以返回不足一页的结果，不能用不合格作品填充；
4. 探索比例是流量充分且候选充足时的实验目标，不是每件作品的固定曝光承诺；
5. 探索配额只在同垂类、同资格候选中计算，不跨垂类平均；
6. 每日按分类统计实际探索曝光占比，作为策略评估依据。

### 5.3 排序公式

初始公式：

```text
score = 0.40 * relevance
      + 0.20 * quality_feedback
      + 0.15 * freshness
      + 0.15 * creator_diversity
      + 0.10 * fairness_debt
      - penalties
```

各项归一化到 `[0, 1]`，`penalties` 为配置的非负惩罚值。

| 因子 | MVP 实现 |
|---|---|
| `relevance` | 分类匹配、用户主动兴趣、作品标签重合度；无主动偏好时使用当前分类内通用候选 |
| `quality_feedback` | 使用有效展示和有效跳转计算平滑 CTR，不直接使用原始点击数 |
| `freshness` | 按审核通过时间或发布时间进行指数衰减，半衰期写入规则配置 |
| `creator_diversity` | 初始分值结合当前页作者出现次数计算，最终由重排保证作者上限 |
| `fairness_debt` | 与同分类、同探索资格作品的目标探索机会和实际探索曝光差距 |
| `penalties` | 重复投稿、失效链接、低可信反馈等粗粒度惩罚；风控细节不公开 |

平滑 CTR 示例：

```text
smoothed_ctr = (valid_outbound_clicks + prior_strength × prior_ctr)
               / (valid_impressions + prior_strength)
```

`prior_strength` 和 `prior_ctr` 均属于规则版本参数。展示量不足时，平滑结果应接近先验值，避免少量点击造成极端排序。

`fairness_debt` 仅作为排序补偿项。可以按同分类合格作品数量估算参考探索机会，再与实际探索曝光比较，并将结果截断到 `[0, 1]`。该参考值不得对外解释为应得固定曝光。

### 5.4 混排与重排

1. 两池分别按分数排序，同分时使用已保存的随机种子打散；
2. 按目标槽位合并，去除跨池重复作品；
3. 检查单页作者上限和相邻作者集中度；
4. 违反限制时，与后续候选进行有限交换；
5. 无法找到合格替代项时，允许减少返回数量或放宽非安全性多样性目标，但不得放宽审核和风控硬条件；
6. 将最终位置、来源池、总分和因子摘要写入 `feed_items`。

### 5.5 规则版本

`rule_versions` 状态：

```text
draft → published → retired
```

约束：

- 已发布版本的配置不得原地修改；
- 修改权重或探索比例必须创建新版本；
- 每个版本保存 `config_json`、`config_hash`、创建人、发布时间、生效时间；
- 推荐请求必须引用一个已发布版本；
- 同一 `feed_key` 的所有分页固定使用同一版本；
- 规则发布、停用和紧急回滚均写审计日志；
- 对外公开原则、统计口径和版本变更，不必公开全部反作弊阈值。

### 5.6 决策记录与复核能力

每次请求始终保存：

- 使用的规则版本、随机种子和分类；
- 返回作品、最终位置、来源池和粗粒度推荐理由；
- 非敏感排序因子摘要；
- 会话内部标识和请求时间。

MVP 不默认保存每次请求的完整候选集。运营复核可采用：

1. 全量 `feed_items` 与每日公平指标；
2. 按比例抽样的候选评分明细，短期保留；
3. 管理员在测试环境用相同规则版本和种子重放；
4. 对具体申诉保存相关候选快照后再处理。

因此，“所有返回结果可解释”和“任意历史请求可逐候选完整重放”是两个不同目标，MVP 只承诺前者及抽样复核能力。

---

## 6. 数据模型

### 6.1 通用约定

- 主键优先使用 UUID，避免暴露连续业务数量；
- 数据库统一保存 UTC 时间，报表默认按 Asia/Shanghai 聚合；
- 金额不是 MVP 数据域，不引入支付或链上资产字段；
- JSONB 只用于规则配置、有限因子摘要和审计元数据，核心筛选字段仍使用关系列；
- 所有时间、状态、外键和唯一约束在数据库层落实，不只依赖应用校验；
- 事件表保存内部会话 ID，不保存完整认证令牌或明文敏感信息。

### 6.2 核心表清单

| 表 | 关键字段 | 用途 |
|---|---|---|
| `users` | `id, email, password_hash, role, status, created_at, deleted_at` | 登录账户与角色 |
| `auth_sessions` | `id, user_id, token_hash, expires_at, revoked_at, created_at` | 登录会话，只保存令牌哈希 |
| `email_tokens` | `id, user_id, purpose, token_hash, expires_at, used_at` | 邮箱验证和密码重置 |
| `creator_profiles` | `user_id, display_name, bio, avatar_key, verified_status` | 创作者公开主页 |
| `social_accounts` | `id, creator_id, platform, profile_url, handle, verify_status` | 原平台身份声明及验证状态 |
| `viewer_sessions` | `id, user_id_nullable, token_hash, first_seen_at, last_seen_at, expires_at` | 匿名/登录浏览会话的内部标识 |
| `categories` | `id, name, slug, parent_id, enabled` | 垂类与分类 |
| `tags` | `id, name, slug` | 标签 |
| `posts` | `id, creator_id, platform, original_url, canonical_url, title, description, cover_key, category_id, status, published_at, approved_at, created_at` | 作品索引 |
| `post_tags` | `post_id, tag_id` | 作品与标签多对多关系 |
| `user_interests` | `user_id, category_id, weight, updated_at` | 用户主动选择的兴趣 |
| `rule_versions` | `id, version_key, status, config_json, config_hash, created_by, published_at, effective_at, created_at` | 推荐规则不可变版本 |
| `feed_requests` | `id, feed_key, page_index, viewer_session_id, user_id_nullable, category_id, rule_version_id, seed, page_size, created_at` | 推荐请求上下文 |
| `feed_items` | `id, feed_request_id, post_id, position, pool, score_total, score_breakdown_json, reason_code, created_at` | 返回结果与决策摘要 |
| `impression_events` | `id, feed_item_id, post_id, viewer_session_id, client_event_id, visible_ms, occurred_at, received_at, is_valid, reason_code` | 展示候选事件及校验结果 |
| `outbound_clicks` | `id, post_id, feed_item_id_nullable, viewer_session_id, occurred_at, is_valid, reason_code` | 站外跳转记录 |
| `post_stats_daily` | `post_id, date, impressions, unique_impressions, outbound_clicks, valid_outbound_clicks` | 作品每日统计 |
| `fairness_metrics_daily` | `date, category_id, rule_version_id, eligible_posts, eligible_creators, explore_impressions, covered_creators, metrics_json` | 探索比例、覆盖率和集中度 |
| `moderation_records` | `id, post_id, reviewer_id, from_status, to_status, decision, reason, created_at` | 审核状态历史 |
| `reports` | `id, reporter_id, post_id, reason, status, created_at` | 用户举报 |
| `appeals` | `id, creator_id, post_id, moderation_record_id, content, status, resolution, handled_by, handled_at, created_at` | 创作者申诉 |
| `audit_logs` | `id, actor_id, action, entity_type, entity_id, request_id, metadata_json, created_at` | 管理操作追加式日志 |
| `jobs` | `id, job_type, payload_json, status, run_at, attempts, locked_at, idempotency_key, last_error, created_at` | 后台任务 |
| `feed_experiments` | `id, experiment_key, variant, viewer_session_id, rule_version_id, assigned_at` | P1 实验分组，可在 P0 预留 |

### 6.3 必要约束与索引示例

```sql
CREATE UNIQUE INDEX uq_users_email
    ON users (lower(email));

CREATE UNIQUE INDEX uq_posts_creator_platform_url
    ON posts (creator_id, platform, canonical_url);

CREATE INDEX ix_posts_feed
    ON posts (category_id, status, approved_at DESC);

CREATE UNIQUE INDEX uq_feed_items_request_post
    ON feed_items (feed_request_id, post_id);

CREATE INDEX ix_feed_items_post_time
    ON feed_items (post_id, created_at DESC);

CREATE UNIQUE INDEX uq_impression_client_event
    ON impression_events (viewer_session_id, client_event_id);

CREATE UNIQUE INDEX uq_valid_impression_feed_item
    ON impression_events (feed_item_id)
    WHERE is_valid = true;

CREATE INDEX ix_impressions_post_time
    ON impression_events (post_id, occurred_at DESC);

CREATE INDEX ix_clicks_post_time
    ON outbound_clicks (post_id, occurred_at DESC);

CREATE UNIQUE INDEX uq_daily_post_stats
    ON post_stats_daily (post_id, date);

CREATE UNIQUE INDEX uq_jobs_idempotency
    ON jobs (job_type, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
```

正式建表时还需补齐外键、状态枚举或检查约束、删除策略和审计表权限。

### 6.4 URL 规范化

`canonical_url` 必须按平台分别实现规范化器：

1. 解析 URL，而非字符串替换；
2. 协议仅允许 HTTPS；
3. 主机名转小写并执行精确白名单匹配；
4. 删除默认端口，拒绝非标准端口；
5. 保留平台作品 ID 所必需的路径或查询参数；
6. 删除明确不影响作品定位的跟踪参数；
7. 不盲目删除所有查询参数；
8. 无法可靠解析时拒绝投稿并提示手动检查；
9. 规范化器使用各平台测试样例做单元测试。

---

## 7. API 设计

### 7.1 通用约定

- API 前缀：`/api/v1`；
- 请求和响应使用 JSON，文件上传使用 `multipart/form-data`；
- 所有写操作执行身份、权限、参数和限流校验；
- 每个请求生成 `request_id`，贯穿应用日志和审计日志；
- 列表接口限制最大页大小；
- 错误响应不暴露 SQL、堆栈、密钥和风控阈值；
- 时间字段使用 ISO 8601；
- 创建投稿、上报事件等重试场景使用幂等键。

错误结构：

```json
{
  "error": {
    "code": "POST_URL_NOT_ALLOWED",
    "message": "暂不支持该作品链接",
    "request_id": "01J..."
  }
}
```

### 7.2 首版端点

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | 公开、限流 | 邮箱注册 |
| `POST` | `/api/v1/auth/login` | 公开、严格限流 | 登录 |
| `POST` | `/api/v1/auth/logout` | 登录 | 注销当前会话 |
| `POST` | `/api/v1/auth/password-reset` | 公开、限流 | 发起密码重置 |
| `GET/PATCH` | `/api/v1/me` | 登录 | 查看或修改个人资料 |
| `GET` | `/api/v1/creators/{id}` | 公开 | 创作者公开主页 |
| `POST` | `/api/v1/posts` | 创作者 | 创建投稿 |
| `PATCH` | `/api/v1/posts/{id}` | 作品所有者 | 修改允许编辑的字段 |
| `GET` | `/api/v1/posts/{id}` | 公开 | 作品详情 |
| `GET` | `/api/v1/feed` | 匿名或登录 | 推荐列表 |
| `GET` | `/api/v1/search` | 匿名或登录 | 标签/关键词搜索 |
| `POST` | `/api/v1/events/impression` | 匿名或登录、限流 | 展示候选事件上报 |
| `GET` | `/out/{post_id}` | 匿名或登录、限流 | 记录并执行安全跳转 |
| `GET` | `/api/v1/creator/dashboard` | 创作者 | 本站统计 |
| `POST` | `/api/v1/reports` | 登录 | 举报作品 |
| `POST` | `/api/v1/appeals` | 创作者 | 提交申诉 |
| `GET` | `/api/v1/admin/moderation` | 审核员 | 审核队列 |
| `POST` | `/api/v1/admin/posts/{id}/review` | 审核员 | 审核处理 |
| `POST` | `/api/v1/admin/rule-versions` | 管理员 | 创建规则草稿 |
| `POST` | `/api/v1/admin/rule-versions/{id}/publish` | 管理员 | 发布规则版本 |
| `GET` | `/api/v1/admin/metrics` | 运营人员 | 指标汇总 |
| `GET` | `/api/v1/admin/audit-logs` | 管理员 | 查询审计日志 |

### 7.3 推荐响应示例

```json
{
  "items": [
    {
      "feed_item_id": "9cf0...",
      "post": {
        "id": "8b76...",
        "title": "AI 工具入门教程",
        "description": "...",
        "cover_url": "https://cdn.example/...",
        "platform": "bilibili",
        "creator": {
          "id": "2d91...",
          "display_name": "示例创作者"
        }
      },
      "pool": "explore",
      "reason_code": "NEW_IN_YOUR_CATEGORY"
    }
  ],
  "next_cursor": "signed-opaque-cursor",
  "rule_public_version": "feed-v1"
}
```

公开响应不返回内部风控分数、完整排序因子或反作弊阈值。

### 7.4 展示上报示例

```json
{
  "feed_item_id": "9cf0...",
  "client_event_id": "7ba0d7d2-...",
  "visible_ms": 1200
}
```

响应使用统一的已接收/已去重语义。客户端不得通过响应判断具体风控命中原因。

---

## 8. 统计、任务与对账

### 8.1 指标口径

- `impressions`：通过服务端校验的卡片展示数；
- `unique_impressions`：统计窗口内按内部浏览会话去重的展示数；
- `outbound_clicks`：安全跳转接口收到的点击请求数；
- `valid_outbound_clicks`：通过基础校验和异常过滤的点击数；
- `outbound_ctr = valid_outbound_clicks / impressions`，分母为零时不计算；
- `creator_coverage`：同分类内至少获得一次有效展示的合格创作者占比；
- `explore_impression_share`：探索池有效展示数 ÷ 全部有效展示数，按分类和规则版本分组。

所有报表显示“本站数据”及统计口径，不展示未获官方授权的原平台播放或转化。

### 8.2 聚合任务

每日任务按作品和日期聚合有效事件：

```text
读取事件时间范围
  → 按 post_id + 业务日期聚合
  → UPSERT post_stats_daily
  → 记录任务完成水位
  → 对账：有效明细数与当次聚合输入一致
```

任务必须可重复执行。迟到事件到达后，允许重算受影响日期，而不是只追加差额。

### 8.3 后台任务实现

- 使用 `SELECT ... FOR UPDATE SKIP LOCKED` 获取待运行任务；
- 任务处理采用“至少一次”语义，业务处理必须幂等；
- 设置最大重试次数和退避时间；
- 超过重试上限进入 `dead` 状态并告警；
- 长期任务保存进度，进程重启后可继续；
- 首版任务类型：邮件发送、每日统计、公平指标、过期事件清理、审计导出、数据库备份触发。

### 8.4 数据对账

每天检查：

1. 有效展示数是否大于对应返回条目数等异常关系；
2. 同一 `feed_item_id` 是否存在多个有效展示；
3. 创作者日报总和是否与分类汇总一致；
4. 无效事件比例是否突然升高；
5. 任务水位是否停滞；
6. 数据库备份和审计导出是否成功。

---

## 9. 审计与透明机制

### 9.1 必须审计的操作

- 登录后台及高风险登录失败；
- 审核、拒绝、下架和恢复作品；
- 处理举报与申诉；
- 创建、发布、停用和回滚推荐规则；
- 修改用户角色、封禁账户；
- 手工修正统计数据；
- 导出用户或事件数据；
- 修改域名白名单和系统配置。

### 9.2 审计记录要求

每条记录包含操作者、动作、对象、请求 ID、时间和必要的前后状态摘要。不得在审计元数据中保存密码、完整会话令牌、重置令牌或不必要的个人信息。

应用数据库账号对 `audit_logs` 只授予 `INSERT` 和 `SELECT`，不授予普通 `UPDATE`、`DELETE`。需要清理时必须通过专门的保留策略和受控迁移执行。

### 9.3 每日完整性导出

每天将前一日审计记录导出到独立对象存储，并生成：

- 按稳定字段顺序序列化的审计文件；
- 文件 SHA-256 摘要；
- 前一日摘要引用；
- 导出时间、记录数和导出任务 ID。

对象存储使用独立凭据，开启版本控制或保留策略（以服务商实际能力为准）。该机制可提升事后发现篡改的能力，但不证明原始事件天然真实，也不替代备份和人工审计。

### 9.4 对外透明报告

试运营后可按周或按月公开：

- 当前公开推荐原则及版本变更；
- 各分类探索展示占比；
- 合格创作者覆盖率；
- 曝光集中度的聚合指标；
- 无效展示和无效点击的总体处置比例；
- 举报、下架和申诉处理的汇总数据；
- 指标口径及已知局限。

报告只展示聚合信息，不公开用户行为明细和可被利用的风控阈值。

---

## 10. 安全设计

### 10.1 身份与权限

- 密码使用成熟慢哈希算法（如 Argon2id，参数通过测试确定）；
- 登录和邮箱令牌只保存哈希，令牌具有过期时间并可撤销；
- 同源 H5 优先使用 `Secure`、`HttpOnly`、适当 `SameSite` 的 Cookie；
- Cookie 写操作必须配套 CSRF 防护，CORS 不使用通配符放行凭据；
- 所有作品修改、审核和统计接口执行对象级权限校验；
- 普通创作者、审核员、运营人员、管理员使用不同角色；
- 后台登录严格限流，公网运营前启用管理员二次验证。

### 10.2 Web 与接口安全

- 全站 HTTPS；
- SQLAlchemy 参数化查询，不拼接 SQL；
- Vue 默认转义文本，MVP 不允许投稿者提交任意 HTML；
- 设置 CSP、`X-Content-Type-Options`、合理的 `Referrer-Policy` 和 frame 限制；
- 对注册、登录、投稿、事件上报、跳转、举报分别限流；
- 请求体、文件大小、页大小和字符串长度均设上限；
- 错误日志不记录密码、Cookie、令牌或完整敏感请求体。

### 10.3 文件上传

- 仅允许明确需要的图片类型；
- 同时检查扩展名、MIME、文件头和实际解码结果；
- 限制文件大小、像素尺寸和解码资源；
- 服务端重新编码图片，移除元数据；
- 使用随机对象键，不直接采用用户文件名；
- 对象存储不开放任意目录写入；
- 头像和封面通过受控 CDN/对象存储地址访问。

### 10.4 SSRF 与开放重定向

MVP 最有效的 SSRF 控制是**不主动抓取投稿 URL**。后续若增加链接预览或有效性检查，必须使用独立网络策略：

- 禁止访问环回、内网、链路本地和保留地址；
- DNS 解析及每次重定向都重新校验；
- 限制协议、端口、响应大小和超时；
- 不让该任务访问云元数据服务；
- 抓取服务与核心数据库网络隔离。

### 10.5 基础反滥用

- 登录和匿名会话均有频次限制；
- 事件使用幂等键，推荐条目与有效展示建立唯一约束；
- 短时间高频点击、循环跳转和明显自动化模式进入无效或复核流程；
- 对异常流量源只保存必要的风控信息；
- 不默认使用侵入式设备指纹；
- 不提供任何“完成任务换曝光”的接口或激励。

---

## 11. 隐私与数据生命周期

以下期限是工程初始建议，正式发布前必须与隐私政策及实际业务需要一致：

| 数据 | 初始处理建议 |
|---|---|
| 安全访问日志中的 IP | 仅用于短期安全和限流，建议 7–30 天滚动删除 |
| 原始展示和点击明细 | 建议 90 天滚动聚合后删除，具体期限发布前确认 |
| 推荐返回记录 | 与申诉复核需要匹配，建议 90 天；抽样候选快照更短 |
| 每日聚合统计 | 去标识化后可保留更久，用于趋势与公平性评估 |
| 登录会话 | 过期或撤销后按保留策略清理 |
| 注销账户 | 删除或匿名化不再需要的资料，保留必要审核记录时限制用途 |
| 备份 | 设定到期轮换；备份中的删除存在延迟，需在政策中说明 |

原则：

- 事件表不保存明文认证令牌；
- 行为分析尽量使用内部随机会话标识；
- 不采集与推荐无关的通讯录、精确位置等信息；
- 数据导出需权限控制和审计；
- 删除流程同时考虑主库、对象存储和备份生命周期。

---

## 12. 部署与运行

### 12.1 起步环境

参考起步负载，可先使用一台国内 2 核 4 GB、约 70 GB SSD 云服务器：

```text
公网
  → 云防火墙，仅开放必要端口
  → Nginx 443
      ├─ /            Vue 静态文件
      ├─ /api/        FastAPI
      └─ /out/        FastAPI 安全跳转

FastAPI → PostgreSQL（仅容器/内网访问）
FastAPI → 对象存储（HTTPS）
Worker  → PostgreSQL 任务表
```

要求：

- PostgreSQL 不暴露公网端口；
- 数据卷、媒体对象和备份分开管理；
- 生产配置通过环境变量或密钥管理注入；
- 开发、测试、生产配置分离；
- 不使用默认密码或共享管理员账户；
- 服务器启用自动安全更新和基础登录告警。

### 12.2 CI/CD

建议流水线：

```text
代码提交
  → 前端 lint / 类型检查 / 测试 / 构建
  → 后端 lint / 类型检查 / 单元测试 / 集成测试
  → 数据库迁移测试
  → 构建镜像
  → 发布前备份
  → 执行向后兼容迁移
  → 滚动重启应用
  → 健康检查与核心冒烟测试
```

数据库变更采用“先扩展、后切换、再清理”的方式。高风险迁移必须先在生产数据副本上演练。

### 12.3 备份与恢复

MVP 内部目标可设为：

- 每日数据库备份并异地保存；
- 定期校验备份文件完整性；
- 封闭测试前至少完成一次真实恢复演练；
- 初始 RPO 目标不超过 24 小时，RTO 目标约 4 小时，均不作为对外 SLA；
- 业务量提高后再引入 WAL 归档、托管数据库和更短恢复目标。

### 12.4 日志、指标与告警

应用使用结构化日志，统一携带 `request_id`，但不记录敏感内容。

最低监控项：

- API 错误率、P50/P95/P99 延迟；
- 数据库连接、慢查询、磁盘和备份状态；
- 推荐请求成功率、空候选率；
- 展示和点击事件量、无效率；
- 后台任务积压、重试和死亡任务；
- 审核队列积压；
- 对象存储上传失败；
- 探索展示占比和创作者覆盖率异常变化。

先使用现有日志、进程监控和邮件/Webhook 告警，达到实际规模后再部署完整可观测性平台。

---

## 13. 测试与验收

### 13.1 单元测试

- 各平台 URL 规范化和危险 URL 拒绝；
- 排序因子边界、平滑 CTR 和新鲜度衰减；
- 两池混排、候选不足回填、跨池去重；
- 作者单页上限和同分随机种子稳定性；
- 事件幂等、过期事件和会话绑定；
- 统计时区、跨日事件和迟到事件重算；
- 权限矩阵和状态机非法流转。

### 13.2 集成测试

- 注册、登录、退出、密码重置和注销；
- 投稿、审核、公开推荐、下架完整流程；
- 未审核、已拒绝、已下架作品不会进入推荐；
- 同一创作者不能修改他人作品；
- 推荐翻页不重复且固定规则版本；
- 重复展示请求不重复计数；
- 点击统计与有效事件可对账；
- 举报、申诉和处理历史完整保留；
- 规则发布和回滚均生成审计记录。

### 13.3 安全测试

- 开放重定向：伪造目标参数、白名单子串、用户信息段、IP、非标准端口；
- SSRF：首版确认不存在任意 URL 服务端抓取入口；
- SQL 注入、XSS、CSRF、CORS 配置；
- 越权访问其他创作者数据和后台接口；
- 暴力登录、事件洪泛、超大文件和恶意图片；
- 会话过期、撤销和令牌日志泄露检查。

### 13.4 公平性不变量测试

使用合成候选集验证：

1. 不合格作品无论分数多高都不会返回；
2. 探索候选不足时能够正确回填；
3. 任一返回页不出现重复作品；
4. 作者上限在候选充分时得到满足；
5. 低展示量作品不会因原始 CTR 偶然值获得异常高分；
6. 同一输入、规则版本和种子的排序结果可复现；
7. 规则变化只影响新 `feed_key`，不影响已开始的翻页；
8. 探索曝光不足时，`fairness_debt` 方向正确且有上限。

公平性测试验证系统是否按规则执行，不将合成数据结果解释为已经实现社会意义上的绝对公平。

### 13.5 发布前演练

- 在目标服务器执行备份恢复；
- 用移动设备测试第三方链接打开体验；
- 进行目标负载下的推荐与事件写入压测；
- 模拟数据库重启、任务进程退出和对象存储不可用；
- 验证审核、下架和紧急关闭推荐的操作手册。

---

## 14. 演进路线

### P0：当前 MVP

- 单体应用、PostgreSQL、对象存储；
- 标签/分类推荐和关键词搜索；
- 主推荐池 + 新人探索池；
- 决策日志、基础反滥用、每日统计；
- 审核、举报、申诉、规则版本和审计导出。

### P1：有真实运营数据后

- 用户主动兴趣优化和“不感兴趣”；
- A/B 实验与更完整的公平指标；
- 抽样候选快照和可视化规则复核；
- 独立缓存或 Redis（仅在测量证明需要时）；
- 更完整的异常流量告警。

### P2：规模和需求均成立后再评估

- 语义向量检索、多臂老虎机；
- 独立事件管道、搜索服务或推荐服务；
- 托管数据库、读写分离和更短恢复目标；
- 官方授权范围内的平台数据同步；
- 与免费探索位完全隔离且明确标识的商业展示位。

### 区块链重新评估条件

只有未来同时出现“多方独立共同写入、缺少可信中心运营方、确有跨机构对账或结算需求、数据可充分脱敏、参与方愿意承担成本”时，才重新评估联盟链或外部哈希锚定。即使满足，也只考虑摘要或哈希，不将用户行为明细、个人信息和作品内容直接上链，不需要发行代币。

---

## 15. MVP 完成定义

只有以下项目全部通过，才可称为架构意义上的 MVP 完成：

- [ ] 创作者能够注册、投稿并分享公开主页；
- [ ] 作品必须经过审核才能公开推荐；
- [ ] 推荐能够执行主池/探索池混排、去重和作者限频；
- [ ] 每次推荐能够关联规则版本、随机种子和返回决策记录；
- [ ] 展示事件具备会话绑定、幂等和服务端有效性校验；
- [ ] 外链只能跳向数据库中的白名单作品地址；
- [ ] 创作者能够查看明确标注为“本站数据”的统计；
- [ ] 有效事件、日报和分类汇总能够完成对账；
- [ ] 举报、申诉、审核和规则变更具有完整历史；
- [ ] 审计日志能够每日导出并生成完整性摘要；
- [ ] 权限、安全、备份恢复和核心异常场景测试通过；
- [ ] 公开规则页说明统计口径、探索原则、局限和申诉方式；
- [ ] 未引入区块链、代币或任何点击换曝光机制。

---

## 16. 开发前需要冻结的配置项

以下事项不阻碍架构搭建，但应在对应模块开发完成前确定：

1. 首个来源平台及其精确域名白名单、URL 测试样例；
2. 首个垂类的分类和标签初表；
3. 邮箱验证、密码重置所用的邮件服务商；
4. 封面尺寸、大小、格式和审核规范；
5. 初始规则版本参数及公开文案；
6. 原始事件、安全日志、候选快照和备份的保留期限；
7. 审核、举报、申诉的处理权限与运营流程；
8. 匿名会话有效期和登录会话有效期；
9. 对象存储、CDN 和备份账号的所有权及权限；
10. 各来源平台在常见移动浏览器中的跳转测试结果。

这些配置应由代码中的默认值、数据库迁移或受控配置统一管理，并能够通过版本记录追溯，不应只存在于个人电脑或口头约定中。
