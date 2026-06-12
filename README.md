# 好用旅记 — 后端服务

多人出行记账与分账小程序的后端 API 服务。

## 技术栈

- **Python** 3.12+
- **FastAPI** 0.115.0 — 异步 Web 框架
- **SQLAlchemy** 2.0.32 — 异步 ORM
- **PostgreSQL** 16 — 数据库
- **Alembic** 1.13.0 — 数据库迁移
- **JWT** (python-jose) — 认证授权
- **openpyxl** — Excel 导出

## 快速开始

### 1. 克隆项目

```bash
cd UsefulTravelogueServer
```

### 2. 创建虚拟环境并安装依赖

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

或者使用 uv：

```bash
uv pip install -r pyproject.toml
```

### 3. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env 文件，填写数据库连接、微信 AppID 等
```

### 4. 启动 PostgreSQL（使用 Docker）

```bash
docker-compose up -d postgres
```

### 5. 执行数据库迁移

```bash
alembic upgrade head
```

### 6. 启动开发服务器

```bash
uvicorn app.main:app --reload
```

访问 API 文档：

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

### 7. 生产部署

```bash
gunicorn -k uvicorn.workers.UvicornWorker -w 4 -b 0.0.0.0:8000 app.main:app
```

或使用 Docker Compose 一键部署：

```bash
docker-compose up -d
```

## 项目结构

```
├── app/
│   ├── main.py                 # FastAPI 应用入口
│   ├── core/                   # 核心模块
│   │   ├── config.py           # 配置类 (pydantic-settings)
│   │   ├── database.py         # 数据库引擎与 Base
│   │   ├── security.py         # JWT 与密码哈希
│   │   └── dependencies.py     # 通用依赖 (get_current_user)
│   ├── models/                 # SQLAlchemy ORM 模型
│   │   ├── user.py
│   │   ├── book.py
│   │   ├── bill.py
│   │   ├── schedule.py
│   │   └── member.py
│   ├── schemas/                # Pydantic 请求/响应模型
│   ├── api/v1/                 # API v1 路由
│   │   └── endpoints/          # 各模块接口实现
│   ├── services/               # 业务逻辑层
│   └── utils/                  # 工具函数与常量
├── migrations/                 # Alembic 迁移
├── docker-compose.yml          # Docker 服务编排
├── Dockerfile                  # 多阶段构建
├── alembic.ini                 # Alembic 配置
└── pyproject.toml              # 项目依赖
```

## API 概览

所有接口前缀 `/api/v1`，需要 `Authorization: Bearer <token>` 认证。

| 模块 | 端点 | 说明 |
|------|------|------|
| 用户 | `POST /user/login` | 微信登录 |
| 用户 | `GET /user/profile` | 获取用户信息 |
| 用户 | `PUT /user/profile` | 更新用户信息 |
| 账本 | `GET /books` | 账本列表 |
| 账本 | `POST /books` | 创建账本 |
| 账本 | `GET /books/:id` | 账本详情 |
| 账本 | `PUT /books/:id` | 更新账本 |
| 账本 | `DELETE /books/:id` | 解散账本 |
| 账单 | `GET /books/:id/bills` | 账单列表 |
| 账单 | `POST /books/:id/bills` | 添加账单 |
| 账单 | `PUT /books/:id/bills/:bid` | 更新账单 |
| 账单 | `DELETE /books/:id/bills/:bid` | 删除账单 |
| 行程 | `GET /books/:id/schedules` | 行程列表 |
| 行程 | `POST /books/:id/schedules` | 添加行程 |
| 行程 | `PUT /books/:id/schedules/:sid` | 更新行程 |
| 行程 | `DELETE /books/:id/schedules/:sid` | 删除行程 |
| 成员 | `POST /books/:id/members` | 添加成员 |
| 成员 | `DELETE /books/:id/members/:mid` | 移除成员 |
| 统计 | `GET /books/:id/statistics` | 支出统计 |
| 分账 | `GET /books/:id/settlements` | 分账方案 |
| 分账 | `GET /books/:id/settlements/team` | 团队总方案 |
| 导出 | `GET /books/:id/export` | 导出 Excel |

## 开发说明

### 微信登录

开发环境下未配置微信 AppID 时，会使用 `dev_openid_{code}` 作为 openid 进行本地测试。
生产环境需在 `.env` 中配置 `WECHAT_APP_ID` 和 `WECHAT_APP_SECRET`。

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

- **smart 模式**：计算各成员净余额，贪心匹配最小化转账链路
- **traditional 模式**：每笔账单按人数均分，逐人列出转账关系
