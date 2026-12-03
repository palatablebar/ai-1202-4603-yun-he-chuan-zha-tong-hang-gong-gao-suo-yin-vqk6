# 运河船闸通航公告索引接口与数据契约规范

## 1. 服务定位

- **包名**：`berthnotice`
- **使用角色**：内河航运调度员
- **主业务对象**：船闸检修与水位限行通告批次
- **主业务结果**：撤单回滚后按生效世代可检索的通航闸室列表
- **核心指标字段**：`channel_depth_m`（标准单位 `m`，兼容辅助单位 `cm`，换算倍率 `0.01`）
- **业务分区字段**：`river_reach`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `brt_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (brt_domain_slot)` |
| `brt_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (brt_rule_id)` |
| `brt_active_lockways` | 在线主目录记录 | `PRIMARY KEY (lock_id)` |
| `brt_staged_lockways` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (brt_batch_id, lock_id)` |
| `brt_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (brt_generation)` |
| `brt_notice_announcements` | 夜航加开公告登记与夜航时段（含撤回状态） | `PRIMARY KEY (brt_announcement_id)` |
| `brt_retraction_ledger` | 撤单幂等台账与撤单生效的目录世代 | `PRIMARY KEY (brt_announcement_id)` |
| `brt_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (lock_id, brt_win_start)` |
| `brt_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(lock_id, brt_sampled_at)` |
| `brt_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (brt_receipt_id)` |
| `brt_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (brt_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/locks` → `200 OK`：执行主查询，返回 `open_locks`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `GET /api/v1/announcements` → `200 OK`：列出夜航加开公告及其撤回状态。
- `POST /api/v1/announcements` → `200 OK` / `400 Bad Request`：登记夜航加开公告与夜航时段（已撤回公告不可复活）。
- `POST /api/v1/announcements/<announcement_id>/retract` → `200 OK` / `400 Bad Request`：撤回加开公告并递增目录世代；仅失效被撤公告自身发布的行，剥离更正行继承的夜航闸名/标签且保留其常航航段，同撤单重试幂等。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

## 4. CLI 子命令约定

- `python3 -m berthnotice init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m berthnotice status`：打印当前数据库状态与四维世代。
- `python3 -m berthnotice search-locks --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m berthnotice demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m berthnotice stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
- `python3 -m berthnotice announce --input <json> / announcements / retract --announcement-id <id>`：从终端登记、查看与撤回夜航加开公告。
