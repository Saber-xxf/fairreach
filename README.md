# 共荐 FairReach

一个以**可解释、可审计、可申诉**为目标的内容公平发现系统。创作者提交第三方平台作品链接，平台审核后通过规则推荐、新人探索和多样性控制分配本站展示机会，并记录推荐依据、有效展示与站外跳转。

本项目不搬运第三方视频，不承诺站外播放或转化，也不采用广告竞价、点击换曝光、代币或区块链机制。

![共荐 FairReach 主页](docs/images/homepage.png)

## 核心特性

- **公平推荐**：主推荐池与新人探索池混排，默认新人探索目标占比为 20%。
- **规则可解释**：保存规则版本、随机种子、候选条件、排序因子、来源池和推荐理由。
- **内容发现**：支持为你推荐、新人探索、最新通过、分类筛选、关键词搜索和游标分页。
- **内容治理**：支持投稿、人工审核、拒绝、下架、举报、申诉和追加式审计。
- **创作者服务**：提供个人资料、主动兴趣、投稿管理和创作者数据台。
- **有效事件统计**：展示候选需达到 50% 可见并持续 1 秒，服务端继续校验、去重。
- **安全跳转**：根据数据库中的白名单目标执行站外跳转，并进行短窗点击去重。
- **账户安全**：提供角色权限、CSRF 防护、一次性密码重置、注销审核及认证接口限流。
- **可视化交互**：真实数据驱动的 Canvas 粒子星图，以及全站低亮度数据星云背景。
- **生产部署**：PostgreSQL 16、Redis、Gunicorn、Nginx HTTPS 与双层限流配置。

## 推荐算法

当前采用**硬过滤＋多因子规则评分＋双池混排＋作者限频**，不使用深度学习推荐。

### 1. 候选过滤

只有审核通过且分类启用的作品可以参与推荐。系统还会应用当前分类、搜索关键词和分页去重条件。

### 2. 多因子评分

```text
总分 =
相关性 × 0.40
+ 质量反馈 × 0.20
+ 新鲜度 × 0.15
+ 创作者多样性 × 0.15
+ 公平补偿 × 0.10
```

| 因子 | 作用 |
|---|---|
| 相关性 | 结合当前分类和用户主动兴趣计算 |
| 质量反馈 | 使用本站有效跳转率，并通过先验参数平滑小样本波动 |
| 新鲜度 | 按审核通过时间衰减，默认半衰期为 14 天 |
| 创作者多样性 | 为多样性重排预留评分项，当前主要依靠作者限频实现去重 |
| 公平补偿 | 对展示量低于候选平均水平的作品给予适度补偿 |

质量反馈使用以下平滑公式：

```text
平滑跳转率 =（有效跳转数 + 20 × 8%）÷（展示数 + 20）
```

### 3. 双池混排与重排

- 审核通过后 7 天内的作品进入新人探索候选。
- 普通推荐每页以约 20% 探索位置为目标，探索不足时由主推荐回填。
- 同一作者每页最多出现 2 件作品。
- 最终使用固定随机种子混排；同一推荐流翻页沿用同一规则版本与种子。
- 每条推荐记录总分、因子分明细、来源池和 `reason_code`，便于复核。

## 技术栈

| 层级 | 技术 |
|---|---|
| 后端 | Python、Flask |
| 数据库 | PostgreSQL 16 |
| 前端 | HTML、原生 JavaScript、CSS、Canvas |
| 缓存与限流 | Redis（生产环境共享计数） |
| 服务与代理 | Gunicorn、Nginx、HTTPS |
| 环境与部署 | Conda、Docker Compose |
| 测试 | Python 单元测试、Playwright 浏览器验证 |

## 快速开始

### 环境要求

- Conda
- Node.js 与 npm
- PostgreSQL 16（可通过项目脚本本地启动）

### 安装与启动

```bash
cd "/Users/feng/code/AI/流量分配"
conda env create -f environment.yml
npm install
npm run db:start
npm run dev -- --host 127.0.0.1 --port 7100
```

访问：`http://localhost:7100`

数据库默认保存在 `.postgres/`，默认连接为：

```text
postgresql://feng@127.0.0.1:5432/fairreach
```

开发模式自动执行迁移，并只在空库时写入演示数据。需要修改连接、密钥或端口时：

```bash
cp .env.example .env
```

停止本地数据库：

```bash
npm run db:stop
```

### 演示账户

| 角色 | 邮箱 | 密码 |
|---|---|---|
| 创作者 | `creator@fairreach.local` | `FairReach2026!` |
| 管理员 | `admin@fairreach.local` | `Admin2026!` |
| 第二创作者 | `studio@fairreach.local` | `Studio2026!` |

以上凭据仅用于本地演示，生产环境默认不播种，不应部署这些账户。

## 测试

先启动 PostgreSQL，再执行：

```bash
npm test
```

当前包含 **15 项测试**，覆盖公开页面、推荐决策、投稿审核、展示与点击去重、权限、申诉、密码重置、资料修改、注销审核、应用限流、代理配置与 CSRF。

测试使用独立的 `fairreach_test` 数据库，不接触演示数据。

## 主要页面与接口

| 页面或接口 | 用途 |
|---|---|
| `/` | 内容发现、推荐搜索与粒子星图 |
| `/fairness` | 推荐规则、统计口径与公平机制 |
| `/submit` | 创作者投稿 |
| `/dashboard` | 创作者数据台 |
| `/admin` | 运营审核与治理 |
| `/settings` | 个人资料、兴趣与账户设置 |
| `GET /api/v1/feed` | 公平推荐与搜索 |
| `POST /api/v1/events/impression` | 展示候选事件上报 |
| `GET /out/{post_id}` | 白名单目标安全跳转 |
| `GET /api/v1/visualization` | 粒子节点、关联与聚合统计 |
| `GET /api/v1/creator/dashboard` | 创作者统计 |
| `GET /health` | Flask 与 PostgreSQL 健康检查 |

## 生产部署

### 直接部署

```bash
conda env create -f environment.yml
cp .env.example .env
# 设置 APP_ENV=production、强随机 FLASK_SECRET_KEY、DATABASE_URL 等参数
conda run -n fairreach flask db-upgrade
APP_ENV=production conda run -n fairreach bash scripts/prod.sh
```

生产模式不会自动迁移或播种，默认启用安全 Cookie。使用可信反向代理时，才设置 `TRUST_PROXY=1` 和对应的 `TRUSTED_HOSTS`。

### Docker Compose

```bash
cp .env.example .env
# 配置强随机密钥、PostgreSQL 密码、Redis 限流存储和 SMTP 参数
npm run cert:dev
docker compose up --build -d
```

本地入口：`https://localhost:8443`。开发自签名证书不能用于公网，正式环境应替换为受信任域名证书。

编排包含 PostgreSQL 16、Redis 7、一次性迁移、Gunicorn Web 和 Nginx 代理。数据库与 Redis 不直接向宿主机发布端口。

## 项目结构

```text
fairreach/
├── app.py                    # Flask 页面、接口与业务流程
├── recommendation.py         # 推荐评分、双池混排与决策留痕
├── db.py                     # 数据库连接、迁移与演示数据
├── migrations/               # PostgreSQL 数据库迁移
├── templates/                # 页面模板
├── static/
│   ├── css/                  # 全站视觉样式
│   └── js/                   # 推荐流、粒子星图与背景动画
├── docs/images/homepage.png  # README 主页截图
├── deploy/                   # Nginx 与生产部署配置
├── scripts/                  # 启动、迁移与证书脚本
├── tests/                    # 自动化测试
└── docker-compose.yml        # 生产编排
```

## 当前边界与后续方向

- 当前是规则推荐，不包含协同过滤、向量召回或深度学习模型。
- 用户兴趣主要来自主动选择，尚未根据行为自动更新兴趣画像。
- 作者限频已实现，但内容语义相似度多样性重排仍待补齐。
- 封面由后端生成 SVG；生产封面上传仍需对象存储、图片重编码和恶意文件检查。
- 开发邮件保存在内存发件箱；生产密码重置需要配置 SMTP。
- 本站只能证明自身推荐与事件记录，不能保证访问者一定是自然人，也不能将站外跳转等同于原平台有效播放。
- 公网部署仍需真实域名与证书验收，并补充 WAF／DDoS、数据库备份和独立审计存储。

后续优先方向：**行为驱动兴趣更新、内容相似度重排、推荐解释可视化，以及更完整的运营公平性分析。**
