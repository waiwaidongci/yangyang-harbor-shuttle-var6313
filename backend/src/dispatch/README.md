# 备用车派车引擎 (`src.dispatch`)

在既有 VAR 双向客流预测之上的确定性派车层。包内不接触数据库、Redis 或
FastAPI，整个状态机可用纯 pytest 验证（`backend/tests/`，37 个用例）。

## 交班条款到代码的对应

| 交班条款 | 实现位置 | 测试 |
|---|---|---|
| 两岸共用一辆备用车，报车在哪岸、有几座 | `types.SpareState` / `ScenarioPlan.position_report()`，`planner.plan_scenario` 每窗只允许一个动作 | `tests/test_shared_bus.py` |
| 一趟后下一窗才到对岸，余客滚入下一窗 | `planner._next_state`（serve/deadhead 跨岸，下一窗才在对岸）、`planner._board`（排队滚存） | `tests/test_transit_and_rollover.py` |
| 沿用原误差门槛，双向六窗正负误差整段套到预测 | `envelope.error_bands` 对有符号误差取绝对值后按 0.8 分位（与 `domain.algorithm` 同一分位），`planning_envelope` 整段加到六个预测窗 | `tests/test_error_envelope.py` |
| 发车前已知客流相同的情景派法相同 | `plan_scenario` 是到达序列与起始岸位的纯函数，`plan_scenarios` 同输入同派法 | `tests/test_determinism_and_clearance.py` |
| 所有情景末窗清队才交班 | `planner._Feasibility` 精确 DFS（按窗序/岸位/双队长度记忆化），`ScenarioPlan.feasible` 与 `cleared_final_window` | `tests/test_determinism_and_clearance.py` |
| 晚到记录按原窗重算余客和余程，无解停发新单 | `ledger.DispatchLedger.late_report` 改原窗序列后整体重算，`replay_with_late_report` 校验；无解置 `frozen`，新接单抛 `InfeasiblePlanError` | `tests/test_ledger.py` |
| 接单与补报并发，先接照跑、补报先确认按新排法 | `DispatchLedger.apply_event` / `apply_in_order` 按确认时间戳仲裁；已接窗位进入 `locked_windows`，票据不变 | `tests/test_ledger.py` |
| 重试不重复派车，凭单回读接单依据 | 同一 `accept_key` 返回原 `OrderTicket`（`duplicate_replay`），不再产生派车 | `tests/test_ledger.py` |

## 派车策略（每窗按成本从低到高选择仍能保证末窗清队的动作）

1. `hold`：备用车留岸，常规班车（每岸 62 座）足以消化排队；
2. `serve`：本岸排队超过常规容量，备用车（20 座）载客跨岸；
3. `deadhead`：空车跨岸预置，以免对岸排队无法在末窗前清空。

可行性用精确搜索而非乐观近似判定：六窗最多 3⁶ 条动作序列，
记忆化后开销可忽略，因此贪心策略的“仍可清队”保证是严格成立的。

## 预测衔接

`envelope.planning_envelope` 同时接受原始计数字段（`outbound_count` /
`inbound_count`）和算法产物字段（`outbound_passengers` /
`inbound_passengers`），输出 `point` / `high` / `low` 三个整数到达情景，
低位情景在零处截断、高位情景向上取整以避免少配座位。
`tests/test_pipeline_integration.py` 用 `domain.fixture` 的合成观测跑通
VAR 回测 → 误差包络 → 三情景清队的完整链路。
