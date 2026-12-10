# TaskFlow API

[![CI](https://github.com/Myq-ruanjianceshi/taskflow-api/actions/workflows/ci.yml/badge.svg)](https://github.com/Myq-ruanjianceshi/taskflow-api/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![Coverage](https://img.shields.io/badge/coverage-100%25%20lines%20%2B%20branches-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

> 一个为「测试工程」而写的小型任务管理 REST API。业务代码刻意保持简单，重点放在**测试分层、质量门禁和缺陷可定位性**上：
> 98 个用例、5 个测试层级、100% 行/分支覆盖率、3 个 Python 版本的 CI 矩阵，以及一个会真正拦下坏提交的聚合门禁。

---

## 这个项目想证明什么

测试不是“跑通就行”。一个可写进简历的测试项目，至少要回答四个问题：

1. **测什么**：哪些风险该由单元测试兜底，哪些必须放到真实 HTTP / 真实进程里验证？
2. **怎么测得稳**：时间、数据库、端口这些不稳定因素如何隔离？
3. **测得够不够**：覆盖率之外，用什么手段证明“断言真的能抓到 bug”？
4. **怎么防回归**：CI 在什么条件下必须变红，红灯时能不能一眼定位？

TaskFlow 用一个小而完整的系统回答这四个问题。

---

## 技术栈

| 类别 | 选型 |
| --- | --- |
| 运行时 | Python 3.11+、FastAPI、Uvicorn |
| 存储 | SQLite（标准库 `sqlite3`，无 ORM） |
| 测试 | pytest、pytest-cov、pytest-xdist、pytest-html、Hypothesis、jsonschema |
| 质量 | ruff（lint + format）、mypy `--strict` |
| CI/CD | GitHub Actions（矩阵构建、质量门禁、制品归档）、Docker |

---

## 架构

```mermaid
flowchart LR
    C[Client] -->|HTTP| A[API layer<br/>FastAPI + Pydantic]
    A --> S[Service layer<br/>validation / workflow]
    S --> R[Repository protocol]
    R --> D[(SQLite)]
    S -.->|injected Clock| T[deterministic time]
    U[Unit tests] -.-> S
    U -.-> R
    I[Integration tests] -.-> A
    I -.-> D
    P[Property tests] -.-> S
    K[Contract tests] -.-> A
    E[E2E tests] -.->|real socket| A
```

四层职责：

- **domain**：纯函数与不可变 `Task`，状态机 `ALLOWED_TRANSITIONS` 只有一处定义；
- **service**：用例编排、参数校验、错误语义，依赖注入仓库与时钟；
- **repository**：`TaskRepository` 协议 + SQLite 实现，可整体替换；
- **api**：路由、Pydantic 模型、统一错误信封（`{"error": {...}}`）。

---

## 快速开始

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate

pip install -e ".[dev]"
pytest                 # 默认串行；加 -n auto 走 xdist 并行
uvicorn taskflow.main:app --reload
```

打开 <http://127.0.0.1:8000/docs> 查看交互式 OpenAPI 文档。

---

## API

| 方法 | 路径 | 成功 | 可能的失败 |
| --- | --- | --- | --- |
| `GET` | `/health` | `200` | — |
| `POST` | `/tasks` | `201` + `Location` | `422` |
| `GET` | `/tasks?status=&q=&limit=&offset=` | `200` | `422` |
| `GET` | `/tasks/{id}` | `200` | `404` / `422` |
| `PATCH` | `/tasks/{id}/status` | `200` | `404` / `409` / `422` |
| `DELETE` | `/tasks/{id}` | `204` | `404` / `422` |

任务状态机（不允许的跳转返回 `409`）：

```text
todo ──► in_progress ──► done
  ▲            │            │
  └────────────┘            │
               ◄────────────┘   (reopen)
```

统一错误信封：

```json
{
  "error": {
    "code": "invalid_transition",
    "message": "cannot move task 3 from todo to done",
    "details": null
  }
}
```

---

## 测试设计

### 分层策略

| 层级 | 目录 | 关注点 | 用例数 |
| --- | --- | --- | --- |
| 单元测试 | `tests/unit` | 领域规则、标题归一化、状态机、Service 编排（内存 fake 仓库 + 可控时钟） | 41 |
| 集成测试 | `tests/integration` | FastAPI + 真实 SQLite：状态码、错误信封、分页、搜索、LIKE 转义、仓库契约 | 39 |
| 契约测试 | `tests/contract` | 用 `jsonschema` 校验真实响应是否符合 `OpenAPI` 组件；文档覆盖每个失败模式 | 12 |
| 属性测试 | `tests/property` | Hypothesis：分页必须划分全集、标题 round-trip、状态机完备性、搜索永不抛错 | 5 |
| 端到端测试 | `tests/e2e` | 启动真实 uvicorn 子进程，通过 TCP 走完整生命周期 | 1 |

合计 **98** 个用例，单核约 3 秒，`-n auto` 约 25 秒（含 xdist 启动与覆盖率合并）。

### 几个关键决策

**纯领域 + 不可变数据。** `Task` 是 frozen dataclass，`transition_to()` 返回新实例，原对象不变。状态机只有一张表，单元测试直接枚举所有 `(source, target)` 组合。

**时钟注入。** `TaskService(repository, clock=...)`，生产环境用 `utc_now`，测试里固定到 `2026-01-15T09:30:00Z`。断言时间字段时不需要 sleep 或容差。

**Repository 协议 + 测试替身。** Service 单元测试使用记录调用的 `InMemoryTaskRepository`，能断言“是否写库、传了什么分页参数”；集成测试再换回真实 SQLite，验证 SQL 与 schema。

**真实边界只测一次。** 只有 e2e 层启动 uvicorn；其余层用 `TestClient` 或直接调用，避免每个用例都为“启动服务器”付成本。

**错误语义分层。** 请求结构不合法 → `422 invalid_request`（Pydantic）；业务规则不合法 → `422 validation_error`（领域）；状态跳转冲突 → `409`；资源不存在 → `404`。契约测试逐条核对 OpenAPI 文档与真实响应。

**让警告变成失败。** `filterwarnings = ["error"]`，配合 lifespan 在关闭时释放 SQLite 连接、fixture 显式清理仓库，避免“测试绿但资源泄漏”的假阳性。

---

## 质量门禁与 CI

`.github/workflows/ci.yml` 在每次 push / PR 时运行，包含 4 个并行/依赖任务和 1 个聚合门禁：

| Job | 内容 | 失败即红灯 |
| --- | --- | --- |
| `lint` | `ruff check` + `ruff format --check` | 是 |
| `typecheck` | `mypy src`（strict） | 是 |
| `test` | Python **3.11 / 3.12 / 3.13** 矩阵；`pytest -n auto --cov --cov-fail-under=90` | 是 |
| `docker` | 构建镜像、启动容器、`/health` + 创建任务冒烟 | 是 |
| `quality-gate` | 汇总上面四个 job 的 `result`，任一非 success 则失败 | 是 |

其它细节：

- 覆盖率低于 **90%** 直接失败（当前 100%）；
- JUnit XML、pytest-html 报告、`coverage.xml` 作为 artifact 归档；
- `concurrency` 按分支取消旧运行，省 Actions 分钟数；
- 建议把 `quality-gate` 设为分支保护的 required check，这样“绿灯”才有约束力。

### 红灯演示（已实际运行）

- **绿灯（main）**：[run 48493445273](https://github.com/Myq-ruanjianceshi/taskflow-api/actions/runs/48493445273)
  lint / typecheck / 3 个版本的测试 / Docker 冒烟 / quality-gate 共 7 个 job 全部 success。
- **红灯（`demo/red-build`）**：[run 48493820050](https://github.com/Myq-ruanjianceshi/taskflow-api/actions/runs/48493820050)
  在 `domain.py` 中把 `todo → done` 加入允许的跳转后：
  - `test_forbidden_transitions_raise[todo-done]`（单元）失败；
  - `test_forbidden_transition_returns_409`（集成）失败；
  - `test_transition_table_is_total`（属性）失败；
  - 三个 Python 版本的 test job 全红，Docker 冒烟被跳过，`quality-gate` 正确失败。

这个演示说明门禁不是装饰：规则被破坏时，红灯会精确指向被破坏的断言，而不是只报一句“测试失败”。

---

## 变异测试

`.github/workflows/mutation.yml` 使用 `mutmut` 对 `domain.py` 做变异扫描，手动触发或每周一凌晨运行（informational，不阻塞合并）。配置在 `pyproject.toml` 的 `[tool.mutmut]`：

```bash
mutmut run
mutmut results
```

覆盖率回答“代码有没有被执行”，变异分数回答“断言有没有真的在检查行为”。两者结合，才能说明测试有效性。

---

## 容器化

```bash
docker build -t taskflow-api .
docker run --rm -p 8000:8000 taskflow-api
```

镜像以非 root 用户运行，内置 `HEALTHCHECK`，CI 中会实际启动容器并做一次创建任务的冒烟验证。

---

## 目录结构

```text
taskflow-api/
├── .github/workflows/
│   ├── ci.yml                 # lint / typecheck / test matrix / docker / quality-gate
│   └── mutation.yml           # 定时或手动触发的 mutmut 扫描
├── docs/
│   └── test-strategy.md       # 测试策略、风险分析与门禁说明
├── src/taskflow/
│   ├── api.py                 # 路由、Pydantic 模型、错误处理
│   ├── domain.py              # 纯领域模型与状态机
│   ├── errors.py              # 带稳定 code 的领域异常
│   ├── main.py                # uvicorn 入口
│   ├── repository.py          # Repository 协议 + SQLite 实现
│   └── service.py             # 用例编排
├── tests/
│   ├── unit/                  # 领域 + Service（fake 仓库）
│   ├── integration/           # API + 真实 SQLite + 仓库 + 入口
│   ├── contract/              # OpenAPI 契约
│   ├── property/              # Hypothesis 不变量
│   ├── e2e/                   # 真实 uvicorn + TCP
│   ├── conftest.py            # 夹具：时钟 / 仓库 / service / client
│   └── fakes.py               # 内存仓库替身与可变时钟
├── Dockerfile
├── pyproject.toml             # 依赖、pytest / coverage / ruff / mypy 配置
└── README.md
```

---

## 简历可以怎么写

> 以下表述均可在仓库中找到对应实现与运行结果，面试时建议打开 Actions 页面演示红灯/绿灯。

- 独立设计并实现 TaskFlow 任务管理 REST API（FastAPI + SQLite，domain/service/repository/api 四层），配套 **5 层、98 个自动化用例**，行覆盖率与分支覆盖率均达 **100%**。
- 基于 GitHub Actions 搭建 CI 质量门禁：`ruff` + `mypy --strict` + pytest（**Python 3.11/3.12/3.13 矩阵**）+ Docker 容器冒烟 + 聚合 `quality-gate`；覆盖率低于 90% 直接失败，JUnit/HTML/coverage 报告自动归档。
- 引入 **Hypothesis 属性测试**验证分页分区、标题 round-trip 与状态机完备性，引入 **OpenAPI 契约测试**保证文档与实现一致；通过注入缺陷分支演示门禁拦截，定位时间从“翻日志”缩短到“看断言”。
- 完成容器化交付（非 root 运行 + `HEALTHCHECK`），把「提交 → 静态检查 → 多版本测试 → 镜像冒烟 → 合并门禁」串成一条可复现的流水线。

如果面试官追问“这些测试到底有没有用”，可以接着讲变异测试与红灯演示——这是大多数 CRUD 项目没有的部分。

---

## 已知局限

- SQLite 单连接 + 进程内锁，适合演示，不适合高并发生产；
- 无鉴权、无审计日志、无软删除；
- 未做性能/压力测试（可以用 Locust 作为下一步）；
- 变异测试目前只覆盖 `domain.py`，尚未扩展到 service/repository。

这些局限是刻意保留的：项目目标是**测试工程能力**，而不是再造一个任务管理 SaaS。

---

## License

MIT
