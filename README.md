> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 运河船闸通航公告索引（`berthnotice`）

面向**内河航运调度员**的纯 Python 3.11 标准库后端服务，围绕**船闸检修与水位限行通告批次**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**撤单回滚后按生效世代可检索的通航闸室列表**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `canal_parser`（航道通告词条解析）**：规范船闸别称与航段缩写并保留字符偏移映射。
- **M2 `notice_staging`（通告增量暂存与撤单）**：隔离坏行通告、乐观锁发布增量，并在夜航加开公告撤回时失效自身行、留存仍可用更正且递增世代。
- **M3 `draft_restriction`（吃水限行与禁航覆盖）**：按半开检修窗口执行禁航硬拦截，回滚不复活已封闸室。
- **M4 `lock_indexer`（航段倒排与闸型召回）**：在当前生效世代上构建航段倒排与吨级适配双路召回。
- **M5 `waterlevel_feed`（水位站双时点观测）**：读取采样与入库双合法的水深观测并在断传时兜底。
- **M6 `passage_planner`（过闸候选排序编排）**：按吃水余量、通航窗口与匹配度生成可通航闸室清单。
- **M7 `bulletin_receipt`（调度回执与世代核对）**：登记调度查询回执，世代更新或禁航变更后拒绝过期复用。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m berthnotice init-db
PYTHONPATH=src python3 -m berthnotice status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m berthnotice search-locks --query "三线深水闸 3000吨" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m berthnotice demo-dirty

# 3. 启动 HTTP 服务（默认端口 18242）
PYTHONPATH=src python3 -m berthnotice serve --host 0.0.0.0 --port 18242
```

> 夜航加开公告撤回：`announce` 登记公告后 `retract` 撤回；撤回即失效的夜航闸名/标签不再参与召回，
> 更正行补充的常航航段继续保留，同批其它加开照常可搜，同一撤单重试幂等。

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18242/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
