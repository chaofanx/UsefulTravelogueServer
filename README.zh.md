# 好用旅记 — 后端服务

[English](README.md) | 简体中文

![好用旅记封面横幅](./docs/images/hero.jpg)

好用旅记（Useful Travelogue）多人出行记账与分账小程序的后端 API 服务。

## 相关仓库

- **小程序前端：** https://github.com/chaofanx/UsefulTravelogue
- **后端 API 服务：** https://github.com/chaofanx/UsefulTravelogueServer

## 技术栈

- **Python** 3.12+（开发环境 3.14）
- **FastAPI** 0.168.5 — 异步 Web 框架
- **SQLAlchemy** 2.1.10 — 异步 ORM（MySQL 驱动 `asyncmy`）
- **MySQL** 9.0 — 数据库
- **Alembic** 1.20.1 — 数据库迁移
- **JWT**（`PyJWT`）— 认证授权
- **SQLAdmin** — 管理后台，挂载在 `/admin`
- **openpyxl** — Excel 导出

## 快速开始

```mermaid
flowchart TB
  MP["微信小程序端 (UsefulTravelogue)<br/>Skyline + TDesign · utils/env.js · AppID"]

  subgraph Stack["Docker Compose 服务端部署栈 (UsefulTravelogueServer)"]
    App["app 容器 (:8000)<br/>FastAPI + Uvicorn · Alembic 迁移"]
    MySQL[("mysql 容器<br/>MySQL 9.0")]
    Vol["Docker Volumes 持久化<br/>MySQL 数据卷 + 上传文件目录"]
  end

  WX["微信开放平台<br/>WECHAT_APP_ID / SECRET<br/>（本地缺省降级为开发 OpenID）"]

  MP -->|"HTTPS · /api/v1 (Bearer JWT)"| App
  App -->|"SQLAlchemy AsyncIO"| MySQL
  App -->|"登录 code 校验"| WX
  MySQL --- Vol
  App --- Vol
```

### 1. 克隆项目

```bash
git clone https://github.com/chaofanx/UsefulTravelogueServer.git
cd UsefulTravelogueServer
```

### 2. 安装依赖

项目使用 [uv](https://docs.astral.sh/uv/) 管理依赖：

```bash
uv sync
# 安装测试依赖：
uv sync --extra dev
```

### 3. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填写数据库连接、微信 AppID/Secret、`SECRET_KEY`、`JWT_SECRET_KEY` 及管理后台账号密码等。

### 4. 启动 MySQL（使用 Docker）

```bash
docker compose up -d mysql
```

### 5. 执行数据库迁移

```bash
uv run alembic upgrade head
```

### 6. 启动开发服务器

```bash
uv run uvicorn app.main:app --reload
```

访问接口文档：

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- 管理后台: http://localhost:8000/admin

### 7. 生产部署

```bash
gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app
```

或使用 Docker Compose 一键部署：

```bash
docker compose up -d
```

## 项目结构

```mermaid
flowchart TB
  subgraph Client["调用方"]
    MP["微信小程序端<br/>Bearer JWT · /api/v1"]
    Doc["Swagger / ReDoc · SQLAdmin (/admin)"]
  end

  subgraph App["FastAPI 异步分层服务 (UsefulTravelogueServer)"]
    API["接口路由与校验<br/>app/api/v1/endpoints · schemas (Pydantic)"]
    Svc["业务逻辑与核心层<br/>app/services · core (JWT / 配置 / 依赖)"]
    ORM["数据访问层 (models)<br/>SQLAlchemy AsyncIO + asyncmy"]
  end

  subgraph Data["持久化与导出"]
    DB[("MySQL 9.0<br/>Alembic 数据库迁移")]
    File["Excel 导出 (openpyxl)<br/>头像与封面上传 (/uploads)"]
  end

  Client --> API
  API --> Svc
  Svc --> ORM
  Svc --> File
  ORM -->|"成功自动 commit / 异常自动 rollback"| DB
```

```
├── app/
│   ├── main.py                 # FastAPI 应用入口
│   ├── core/                   # 核心模块
│   │   ├── config.py           # 配置类 (pydantic-settings)
│   │   ├── database.py         # 数据库引擎与 Base
│   │   ├── security.py         # JWT 与密码哈希
│   │   ├── dependencies.py     # 通用依赖 (get_current_user、账本级权限校验)
│   │   └── exceptions.py       # 业务异常
│   ├── models/                 # SQLAlchemy ORM 模型
│   │   ├── user.py
│   │   ├── book.py
│   │   ├── bill.py
│   │   ├── schedule.py
│   │   ├── member.py
│   │   ├── feedback.py
│   │   ├── settlement_record.py
│   │   └── system_config.py
│   ├── schemas/                # Pydantic 请求/响应模型
│   ├── api/v1/                 # API v1 路由
│   │   └── endpoints/          # 各模块接口实现
│   ├── services/               # 业务逻辑层
│   ├── admin/                  # SQLAdmin 管理后台
│   └── utils/                  # 工具函数与常量
├── migrations/                 # Alembic 迁移
├── tests/                      # pytest 测试
├── docker-compose.yml          # Docker 服务编排
├── Dockerfile                  # 多阶段构建
├── alembic.ini                 # Alembic 配置
└── pyproject.toml              # 项目依赖
```

## API 概览

所有接口前缀 `/api/v1`，响应统一为 `{code, message, data}` 结构。除登录接口外，其余接口需要 `Authorization: Bearer <token>` 认证。

| 模块 | 端点 | 说明 |
|------|------|------|
| 用户 | `POST /user/login` | 微信登录 |
| 用户 | `GET /user/profile` | 获取用户信息 |
| 用户 | `PUT /user/profile` | 更新用户信息 |
| 账本 | `GET /books` | 账本列表 |
| 账本 | `POST /books` | 创建账本 |
| 账本 | `GET /books/{id}` | 账本详情 |
| 账本 | `PUT /books/{id}` | 更新账本 |
| 账本 | `PUT /books/{id}/aliases` | 更新成员别名 |
| 账本 | `DELETE /books/{id}` | 解散账本 |
| 账单 | `GET /books/{id}/bills` | 账单列表 |
| 账单 | `POST /books/{id}/bills` | 添加账单 |
| 账单 | `PUT /books/{id}/bills/{bill_id}` | 更新账单 |
| 账单 | `DELETE /books/{id}/bills/{bill_id}` | 删除账单 |
| 行程 | `GET /books/{id}/schedules` | 行程列表 |
| 行程 | `POST /books/{id}/schedules` | 添加行程 |
| 行程 | `PUT /books/{id}/schedules/{schedule_id}` | 更新行程 |
| 行程 | `DELETE /books/{id}/schedules/{schedule_id}` | 删除行程 |
| 成员 | `POST /books/{id}/members` | 添加成员 |
| 成员 | `POST /books/{id}/join` | 通过邀请加入账本 |
| 成员 | `DELETE /books/{id}/members/{member_id}` | 移除成员 |
| 统计 | `GET /books/{id}/statistics` | 支出统计 |
| 分账 | `GET /books/{id}/settlements` | 分账方案 |
| 分账 | `GET /books/{id}/settlements/team` | 团队总方案 |
| 分账 | `GET /books/{id}/settlements/records` | 已还款（结算）记录列表 |
| 分账 | `POST /books/{id}/settlements/records` | 新增结算记录 |
| 分账 | `DELETE /books/{id}/settlements/records/{record_id}` | 删除结算记录 |
| 导出 | `GET /books/{id}/export` | 导出 Excel |
| 反馈 | `POST /feedback` | 提交意见反馈 |
| 系统 | `GET /system/about` | 关于信息 |
| 系统 | `GET /system/emojis` | 「其他」分类可选 emoji 列表 |
| 系统 | `GET /system/categories` | 账单分类列表 |
| 系统 | `GET /system/exchange-rates` | 币种与人民币汇率 |
| 上传 | `POST /upload` | 上传图片（头像/封面），返回 `/uploads/...` 相对路径，由 StaticFiles 提供访问 |

## TripMap 联动（可选）

启用联动前应用数据库迁移至 `015`（`uv run alembic upgrade head`）。两个项目的账户和数据库仍然独立，只关联**旅行日期范围一致的已有账本**。

- **扫码关联（推荐）：** 在 TripMap 所选行程生成有效期 5 分钟的二维码。在小程序打开相应账本，创建者扫码后核对行程名称、旅行日期，再明确确认。TripMap 通过私有凭据轮询确认后完成关联，扫码确认后、TripMap 领取凭据前仅为临时预约。
- **关联码（备选）：** 账本创建者在小程序生成有效期 10 分钟的一次性关联码，在 TripMap 对应行程中填写。
- 待领取的扫码确认会暂时占用账本，不能重复扫码确认其他行程或使用关联码绑定。未领取前可取消，领取后取消二维码不会解除关联；账本创建者仍可作废临时预约或解除关联。TripMap 首次领取响应丢失时可在原 5 分钟有效期内重试。若已过期、小程序显示关联成功但 TripMap 未保存响应，请先在小程序解除关联后重新开始。

同步仅复制已排程的地点（日期、地点名称、地址、GCJ-02 坐标、具体时间和顺序），不修改账本名称、日期、预算、成员或账单数据。重复同步会更新已导入地点，而非重复创建。TripMap 中移除的地点会在同步结果中提示，账本内原记录及其关联账单保留；已导入字段将在下次同步时刷新；备注仅保留在本地账本，不会同步或覆盖（接口中的可选 notes 字段须为空或 null）。两端均可解除关联，账本创建者也可作废未使用的关联码。解除关联不删除已导入行程。

接口前缀为 `/api/v1/integrations/tripmap`。账本状态、生成关联码和解绑使用创建者的 JWT；`POST /link` 签发的独立凭据只允许同步和解除该账本的 TripMap 关联。扫码接口位于 `/api/v1/integrations/tripmap/qr`：start 返回扫码码与独立的轮询凭据，preview 和 approve 使用账本创建者的 JWT，status 和 cancel 使用轮询凭据。二维码中只包含 `tripmap-link:v1:<code>`，不包含轮询凭据或同步令牌。生产环境须使用 HTTPS，二维码、关联码和凭据不得公开，TripMap 轮询及同步凭据仅保存在服务端；好用旅记服务端只保存其摘要，不在普通行程、账本接口返回。结账锁定后不能关联或同步，但仍可解除关联。

## 开发说明

### 测试

```bash
pytest
```

测试使用 SQLite（`test.db`）而非 MySQL，通过 `Base.metadata.create_all` 建表，不会执行 Alembic 迁移。

### 微信登录

开发环境下未配置微信 `WECHAT_APP_ID` 时，会使用 `dev_openid_{code}` 作为 openid 进行本地测试。生产环境需在 `.env` 中配置 `WECHAT_APP_ID` 和 `WECHAT_APP_SECRET`。

### 数据库迁移

```bash
# 生成新迁移（模型变更后）
alembic revision --autogenerate -m "描述变更"

# 执行迁移
alembic upgrade head

# 回滚一个版本
alembic downgrade -1
```

### 分账算法

```mermaid
flowchart TB
  subgraph Trad["traditional 逐笔均分（共 4 笔转账）"]
    T_B["小红"] -->|"餐费 ¥100"| T_A["小明"]
    T_C["小刚"] -->|"餐费 ¥100"| T_A
    T_A -->|"门票 ¥50"| T_B
    T_C -->|"门票 ¥50"| T_B
  end

  subgraph Smart["smart 净余额智能结算（仅 1 笔转账）"]
    S_C["小刚<br/>净余额 -¥150"] -->|"最优匹配 ¥150"| S_A["小明<br/>净余额 +¥150"]
    S_B["小红<br/>净余额 ¥0（已结平）"]
  end
```

- **smart 模式**：计算各成员净余额，贪心匹配以最小化转账链路
- **traditional 模式**：每笔账单按人数均分，逐人列出转账关系
