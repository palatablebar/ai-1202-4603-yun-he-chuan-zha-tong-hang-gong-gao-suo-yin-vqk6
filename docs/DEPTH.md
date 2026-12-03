# 运河船闸通航公告索引架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（索引增量发布与撤单回滚）
- **服务角色**：面向内河航运调度员，承接船闸检修与水位限行通告批次并输出撤单回滚后按生效世代可检索的通航闸室列表
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 航道通告词条解析 | 规范船闸别称与航段缩写并保留字符偏移映射。 | `src/berthnotice/canal_parser/contracts.py`, `src/berthnotice/canal_parser/voyage_terms.py`, `src/berthnotice/canal_parser/service.py` | `tests/test_canal_parser.py` |
| M2 | 通告增量暂存与撤单 | 隔离坏行通告、乐观锁发布增量，并在夜航加开公告撤回时失效自身行、留存仍可用更正且递增世代。 | `src/berthnotice/notice_staging/contracts.py`, `src/berthnotice/notice_staging/delta_commit.py`, `src/berthnotice/notice_staging/retraction.py`, `src/berthnotice/notice_staging/service.py` | `tests/test_notice_staging.py`, `tests/test_announcement_retraction.py` |
| M3 | 吃水限行与禁航覆盖 | 按半开检修窗口执行禁航硬拦截，回滚不复活已封闸室。 | `src/berthnotice/draft_restriction/contracts.py`, `src/berthnotice/draft_restriction/closure_fence.py`, `src/berthnotice/draft_restriction/service.py` | `tests/test_draft_restriction.py` |
| M4 | 航段倒排与闸型召回 | 在当前生效世代上构建航段倒排与吨级适配双路召回。 | `src/berthnotice/lock_indexer/contracts.py`, `src/berthnotice/lock_indexer/reach_recall.py`, `src/berthnotice/lock_indexer/service.py` | `tests/test_lock_indexer.py` |
| M5 | 水位站双时点观测 | 读取采样与入库双合法的水深观测并在断传时兜底。 | `src/berthnotice/waterlevel_feed/contracts.py`, `src/berthnotice/waterlevel_feed/gauge_history.py`, `src/berthnotice/waterlevel_feed/service.py` | `tests/test_waterlevel_feed.py` |
| M6 | 过闸候选排序编排 | 按吃水余量、通航窗口与匹配度生成可通航闸室清单。 | `src/berthnotice/passage_planner/contracts.py`, `src/berthnotice/passage_planner/transit_order.py`, `src/berthnotice/passage_planner/service.py` | `tests/test_passage_planner.py` |
| M7 | 调度回执与世代核对 | 登记调度查询回执，世代更新或禁航变更后拒绝过期复用。 | `src/berthnotice/bulletin_receipt/contracts.py`, `src/berthnotice/bulletin_receipt/voyage_proof.py`, `src/berthnotice/bulletin_receipt/service.py` | `tests/test_bulletin_receipt.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-05 | 暂存批次中混入缺编号或负值坏行时，仅隔离坏行并落盘合法行，且不污染在线目录 | `src/berthnotice/notice_staging/delta_commit.py` | `tests/test_notice_staging.py::TestLockNoticeCatalog::test_stage_isolates_dirty_rows` |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/berthnotice/draft_restriction/closure_fence.py` | `tests/test_draft_restriction.py::TestLockNoticeRestriction::test_half_open_window_boundary` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/berthnotice/notice_staging/service.py` | `tests/test_notice_staging.py::TestLockNoticeCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/berthnotice/bulletin_receipt/voyage_proof.py` | `tests/test_bulletin_receipt.py::TestLockNoticeAudit::test_atomic_receipt_export_and_reload` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/berthnotice/bulletin_receipt/service.py` | `tests/test_bulletin_receipt.py::TestLockNoticeAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/berthnotice/lock_indexer/reach_recall.py` | `tests/test_lock_indexer.py::TestLockNoticeRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/berthnotice/draft_restriction/service.py` | `tests/test_draft_restriction.py::TestLockNoticeRestriction::test_restriction_survives_catalog_restore` |
| TRAP-45 | 严格匹配无命中时按预设层级记录放宽轨迹或返回明确零结果/拒答状态码 | `src/berthnotice/lock_indexer/reach_recall.py` | `tests/test_lock_indexer.py::TestLockNoticeRecall::test_zero_result_or_relaxation_trace` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/berthnotice/waterlevel_feed/gauge_history.py` | `tests/test_waterlevel_feed.py::TestLockNoticeTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-53 | 上游词典、目录、禁售或遥测任一变更均推进对应世代位并向回执与审计模块实时传播 | `src/berthnotice/bulletin_receipt/service.py` | `tests/test_bulletin_receipt.py::TestLockNoticeAudit::test_edition_vector_propagation` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/berthnotice/canal_parser/service.py` | `tests/test_canal_parser.py::TestLockNoticeLexicon::test_dirty_query_graceful_degradation` |
| TRAP-55 | 夜航加开公告撤回时仅失效其自身目录行，保留更正补充的常航航段；撤回即失效的闸名/标签不参与召回打分，回滚与延迟发布不复活失效词条，同撤单重试幂等 | `src/berthnotice/notice_staging/retraction.py`, `src/berthnotice/notice_staging/service.py`, `src/berthnotice/lock_indexer/reach_recall.py` | `tests/test_announcement_retraction.py` |
