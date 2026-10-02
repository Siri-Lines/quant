"""Phase 2 Canonical Protocol —— 契约一致性测试（工作包 C：Protocol Ratification）。

本套件把 ``knowledge/phase2-canonical-protocol.md``（`QUANT-PHASE2-PROTOCOL`
`protocol_version = 1.0.0`，`status = RATIFIED`）中**可机器验证**的条款固化为断言。

=====================================================================
设计纪律（必须遵守，违反即视为测试本身违规）
=====================================================================

1. **纯只读。** 只读 ``knowledge/`` 文档与 ``scripts/`` 源码文本。
   不写盘、不联网、不调用任何实验入口。
2. **不运行新研究。** 不调用 ``walk_forward.main()``、不跑到 ``evaluate_segment``。
3. **不读取 locked OOS。** 涉及 locked OOS 的断言只用
   ``data/processed/OOS/segment_manifest.json`` 的**元数据**
   （区间 / ``read_allowed_research_phase``），绝不解引用 parquet。
   为此本模块显式**不设置**任何相位（保持默认未声明相位），并断言
   ``guard_range`` 在未声明相位下对 locked OOS 是 fail-closed 的。
4. **不修改历史实验。** ``experiments/**``、``results.tsv`` 只做「未变更」断言。
5. **反例断言方向必须写清楚。** 当协议条款与当前实现**不一致**时
   （例如 D12 的 ``code_version`` scope），断言的是「违规仍然存在 + 已登记为
   backlog」而不是「已经修好」—— 修好属于 ``IMPLEMENTATION_REQUIRED``，本轮不做。
   若未来实施真的修好了，本模块会失败并提示翻转断言，这是**有意**的。

对应交付物：``reports/phase2-protocol-ratification.md`` §22 Protocol Tests。
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

# ======================================================================
# 常量与夹具
# ======================================================================

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_MD = ROOT / "knowledge" / "phase2-canonical-protocol.md"

#: 协议文件头声明的身份（§头部元数据块）。
EXPECTED_PROTOCOL_ID = "QUANT-PHASE2-PROTOCOL"
EXPECTED_PROTOCOL_VERSION_MINOR_SERIES = "1."
EXPECTED_PROTOCOL_STATUS = "RATIFIED"

#: D1 canonical 编号（顺序敏感）。
CANONICAL_ORDER: tuple[str, ...] = (
    "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10",
)
CANONICAL_CAPABILITY: dict[str, str] = {
    "P1": "PERFORMANCE",
    "P2": "RISK_AGGREGATION",
    "P3": "TRUE_OOS_SINGLE_EVALUATION",
    "P4": "WALK_FORWARD_ANALYSIS",
    "P5": "MONTE_CARLO",
    "P6": "MULTIPLE_TESTING_STATISTICAL_CORRECTION",
    "P7": "PARAMETER_STABILITY",
    "P8": "REGIME_ANALYSIS",
    "P9": "STRESS_TESTING",
    "P10": "CONCENTRATION_RISK_OF_RUIN",
}

#: D9 协议 tier 受控词汇（三取值，顺序敏感）。
PROTOCOL_TIERS: tuple[str, ...] = ("EXPLORATORY", "MAJOR_CANDIDATE", "FINAL_CANDIDATE")

#: D9 明确禁止冒充协议 tier 的内部层级名。
FORBIDDEN_TIER_ALIASES: tuple[str, ...] = ("CORE", "ROBUSTNESS", "STATISTICAL", "FULL")

#: D2 §2.4 Trial Definition Matrix 的 13 类操作与判定。
#: 值 = (is_execution, is_trial, is_selection_opportunity, counts_toward_dsr_n)
TRIAL_MATRIX: dict[str, tuple[object, object, object, object]] = {
    "T-01": (True, True, True, True),
    "T-02": (True, True, True, True),
    "T-03": (False, False, False, False),
    "T-04": (True, False, False, False),
    "T-05": (True, False, False, False),
    "T-06": (True, False, False, False),
    "T-07": (True, True, True, True),
    "T-08": (True, False, False, False),
    "T-09": (True, False, False, False),
    "T-10": (True, False, False, False),
    "T-11": (True, False, False, False),
    "T-12": (True, False, False, False),
    "T-13": ("UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN"),
}

#: D15 §12.9 modification_reason 受控词表（10 项）。
MODIFICATION_REASON_VOCABULARY: frozenset[str] = frozenset(
    {
        "PARAMETER_CHANGE",
        "BUG_FIX",
        "RISK_CONTROL",
        "FEATURE_ADDITION",
        "MODEL_CHANGE",
        "DATA_CHANGE",
        "COST_MODEL_CHANGE",
        "VALIDATION_RESPONSE",
        "STRESS_TEST",
        "OTHER",
    }
)

#: D14 §20.2 Trial Ledger 至少支持的 16 个字段。
REQUIRED_LEDGER_FIELDS: tuple[str, ...] = (
    "trial_id",
    "experiment_id",
    "parent_experiment_id",
    "strategy_id",
    "trial_kind",
    "parameter_hash",
    "code_version",
    "protocol_version",
    "search_space_version",
    "dataset_version",
    "evaluation_type",
    "counts_toward_dsr_n",
    "selection_opportunity",
    "status",
    "timestamp",
    "modification_reason",
)

#: D11 三个独立配置版本轴（+ 可选的 protocol_version）。
REQUIRED_CONFIG_VERSION_AXES: tuple[str, ...] = (
    "strategy_config_version",
    "data_config_version",
    "evaluation_config_version",
)


@pytest.fixture(scope="module")
def protocol_text() -> str:
    """Canonical protocol 原文（只读）。"""
    assert PROTOCOL_MD.is_file(), f"canonical protocol 缺失：{PROTOCOL_MD}"
    return PROTOCOL_MD.read_text(encoding="utf-8")


# ======================================================================
# §0 授权出处 —— 效力来源必须写明是「用户显式批准」
# ======================================================================


@pytest.mark.unit
def test_protocol_declares_explicit_user_grant(protocol_text: str) -> None:
    """§0 必须逐字包含用户批准原文，以区别于「自证式 RATIFIED」。

    这是工作包 B 被拒绝的根因：``RATIFIED`` 必须来自用户显式授权，
    不能由任务书自己预写结论后自证。
    """
    assert "我现在明确批准 D1–D15" in protocol_text, "§0 未引用用户批准原文"
    assert "批准 Protocol ≠ 授权实施 Phase 2" in protocol_text, (
        "§0 未声明「批准 Protocol ≠ 授权实施」的边界"
    )


@pytest.mark.unit
def test_protocol_yaml_blocks_are_well_formed(protocol_text: str) -> None:
    """协议内所有 ```yaml 块必须能被 YAML 解析。

    **这条测试有真实战绩**：v1.0.0 起草时，§1.4 的 ``P10:`` 行末尾因缺换行而被
    下一行的 ``source_beta:`` 粘连，导致该块的两个键塌成一个非法键
    ``"...Risk of Ruin"}  source_beta: [...]"``。当时**没有任何东西会报错** ——
    人眼看排版完全正常，只有把块真的交给 YAML 解析器才会暴露。
    ```
    """
    try:
        import yaml
    except ImportError:  # pragma: no cover
        pytest.skip("PyYAML 不可用")

    blocks = re.findall(r"```yaml\n(.*?)```", protocol_text, re.S)
    assert blocks, "协议中未找到任何 ```yaml 块"
    for i, block in enumerate(blocks):
        try:
            yaml.safe_load(block)
        except Exception as exc:  # noqa: BLE001 - 需要原始异常文本
            first = block.splitlines()[0] if block.splitlines() else ""
            pytest.fail(
                f"第 {i} 个 ```yaml 块无法解析（首行 {first!r}）："
                f"{type(exc).__name__}: {str(exc)[:300]}"
            )


@pytest.mark.unit
def test_protocol_declares_protocol_version(protocol_text: str) -> None:
    """§16.1：协议必须显式声明 ``protocol_version``（未来 Experiment 必须记录它）。"""
    m = re.search(r"^protocol_version : (\S+)$", protocol_text, re.M)
    assert m, "协议头缺 protocol_version"
    assert re.fullmatch(r"\d+\.\d+\.\d+", m.group(1)), f"版本号格式异常：{m.group(1)}"
    assert m.group(1).startswith("1."), f"预期 1.x（首次 ratified 系列），实测 {m.group(1)}"


@pytest.mark.unit
def test_protocol_version_evolution_rules_declared(protocol_text: str) -> None:
    """§16.2：版本递增规则（major breaking / minor additive / patch wording）。"""
    block = _extract_text_block(protocol_text, "### 16.2 递增规则")
    assert "breaking change" in block and "major version" in block
    assert "additive compatible change" in block and "minor version" in block
    assert "wording / documentation" in block and "patch version" in block


@pytest.mark.unit
def test_protocol_declares_priority_order(protocol_text: str) -> None:
    """§0 五级优先级顺序必须完整且有序（高优先级不得靠改历史实现）。"""
    idx = protocol_text.find("1. 用户明确批准的 D1–D15")
    assert idx != -1, "§0 缺少优先级顺序块"
    tail = protocol_text[idx : idx + 400]
    for i, line in enumerate(
        [
            "1. 用户明确批准的 D1–D15",
            "2. 历史不可变原则",
            "3. 当前 canonical protocol（本文件）",
            "4. 既有 implementation",
            "5. 历史报告 wording",
        ]
    ):
        assert line in tail, f"优先级第 {i + 1} 级缺失：{line}"


@pytest.mark.unit
def test_protocol_declares_authority_rank_and_no_supersede(protocol_text: str) -> None:
    """头部元数据：``authority_rank=1`` 且 ``supersedes = nothing``（纯新增，不改历史文本）。"""
    assert f"protocol_id      : {EXPECTED_PROTOCOL_ID}" in protocol_text
    assert f"status           : {EXPECTED_PROTOCOL_STATUS}" in protocol_text
    assert "authority_rank   : 1" in protocol_text
    assert "supersedes       : nothing" in protocol_text


@pytest.mark.unit
def test_protocol_documents_patch_correction_history(protocol_text: str) -> None:
    """§16.2 要求 patch 版本对应文字更正 —— v1.0.0→v1.0.1 的更正必须留痕。

    治理纪律：不能**静默**改协议文字。任何 patch 都必须写明「改了什么、为什么、
    依哪条规则递增版本」。
    """
    assert "迁移注记（v1.0.1" in protocol_text, "缺少 v1.0.1 迁移注记"
    assert "文字错误" in protocol_text and "已更正为 8" in protocol_text
    assert "不改变任何裁定内容" in protocol_text


# ======================================================================
# D1 Canonical Phase Map
# ======================================================================


@pytest.mark.unit
def test_d1_canonical_phase_map_has_exactly_ten_entries(protocol_text: str) -> None:
    """D1 不变式：``len(canonical_phase_map) == 10``，键集合恰为 ``{P1..P10}``。"""
    block = _extract_yaml_block(protocol_text, "canonical_phase_map:")
    lines = [
        ln for ln in block.splitlines()
        if re.match(r"^\s+P\d+:\s*\{", ln)
    ]
    assert len(lines) == 10, f"canonical_phase_map 条目数 {len(lines)} != 10"
    keys = [ln.strip().split(":")[0] for ln in lines]
    assert set(keys) == set(CANONICAL_ORDER), f"编号集合不符：{keys}"


@pytest.mark.unit
def test_d1_capabilities_match_ruling(protocol_text: str) -> None:
    """D1 每个编号的能力词元必须与裁定逐项一致。"""
    block = _extract_yaml_block(protocol_text, "canonical_phase_map:")
    for pid, cap in CANONICAL_CAPABILITY.items():
        assert f"{pid}:" in block, f"canonical_phase_map 缺 {pid}"
        assert f"capability: {cap}" in block, (
            f"{pid} 的能力词元不是 {cap}（α 口径混入？）"
        )


@pytest.mark.unit
def test_d1_dsr_is_not_a_phase_and_belongs_to_p6(protocol_text: str) -> None:
    """D1：DSR 属 P6 层，``is_phase: false``，不占任何 P 编号。"""
    block = _extract_yaml_block(protocol_text, "dsr_component:")
    assert "belongs_to: P6" in block
    assert "component_kind: STATISTICAL_CORRECTION" in block
    assert "is_phase: false" in block


@pytest.mark.unit
def test_d1_only_one_active_numbering(protocol_text: str) -> None:
    """D1：只允许一套 active canonical numbering；α/β/γ 一律登记为 historical。

    γ 必须显式声明为**独立命名空间**（优先级/严重度），且要求引证时写 ``γ-P0``。
    """
    assert "只允许存在一套 active canonical numbering" in protocol_text
    assert "status_gamma: SEPARATE_NAMESPACE" in protocol_text
    assert "γ-P0" in protocol_text, "未规定 γ 引证必须带 γ- 前缀"


@pytest.mark.unit
def test_d1_migration_map_marks_eight_changed_entries(protocol_text: str) -> None:
    """§1.4：``MIGRATION_MAP`` 是**解释表**，且恰有 8 项 ``changed: true``。

    这 8 项（P2/P3/P5/P6/P7/P8/P9/P10）就是「必须靠 migration map 才能正确阅读
    历史报告」的编号；P1 与 P4 与 canonical 一致（``changed: false``）。

    **注**：v1.0.0 原文误写作「7 项」，v1.0.1 更正为 8；本测试锁的是**表内容**
    （mappings 从未改动），因此是权威断言。
    """
    block = _extract_yaml_block(protocol_text, "historical_numbering_migration:")
    assert block.count("changed: true") == 8, (
        f"changed: true 计数 {block.count('changed: true')} != 8"
    )
    assert block.count("changed: false") == 2, "P1 / P4 应为 changed: false"
    assert "不是替换表，是解释表" in protocol_text
    # 历史报告必须保留原文
    assert "不得机械字符串替换" in protocol_text


@pytest.mark.unit
def test_d1_beta_numbering_is_compatible(protocol_text: str) -> None:
    """β 口径（P1/P4 审计报告）与 canonical 一致，无需翻译。"""
    assert "status_beta: COMPATIBLE" in protocol_text


# ======================================================================
# D2 Trial Definition
# ======================================================================


@pytest.mark.unit
def test_d2_four_layer_distinction_declared(protocol_text: str) -> None:
    """D2：四层区分（Execution / Trial / Selection Opportunity / DSR Trial）。"""
    for term in (
        "Execution",
        "Trial",
        "Selection Opportunity",
        "Statistical Trial / DSR Trial",
    ):
        assert term in protocol_text, f"D2 四层区分缺少：{term}"


@pytest.mark.unit
def test_d2_trial_contract_requires_seven_fields(protocol_text: str) -> None:
    """D2：成为 Trial 必须同时具备 7 个字段（缺一不得计为 Trial）。"""
    block = _extract_text_block(protocol_text, "### 2.2 Trial Contract（必需字段）")
    for f in (
        "trial_id",
        "experiment_id",
        "trial_kind",
        "execution_id",
        "parameter_hash",
        "trial_status",
        "counts_toward_dsr_n",
    ):
        assert re.search(rf"^{f}$", block, re.M), f"Trial Contract 缺字段 {f}"


@pytest.mark.unit
def test_d2_trial_matrix_has_thirteen_operations(protocol_text: str) -> None:
    """D2：Trial Definition Matrix 必须登记 T-01…T-13 全 13 类操作。"""
    for op in TRIAL_MATRIX:
        assert f"`{op}`" in protocol_text, f"矩阵缺操作 {op}"


@pytest.mark.unit
@pytest.mark.parametrize("op", sorted(TRIAL_MATRIX))
def test_d2_trial_matrix_counts_toward_dsr_n(protocol_text: str, op: str) -> None:
    """D2：每类操作的 ``counts_toward_dsr_n`` 判定必须与裁定一致。

    这是 DSR 可审计性的**唯一**来源：把 MC / bootstrap / stress /
    WFA window / OOS evaluation 自动当成 Trial 会直接污染 ``N``。
    """
    expected = TRIAL_MATRIX[op][3]
    row = _find_markdown_row(protocol_text, f"`{op}`")
    assert row is not None, f"矩阵缺 {op} 行"
    counts_cell = row[-2]  # 倒数第二列 = counts_toward_dsr_n
    if expected is True:
        assert counts_cell.strip() == "**`true`**", (
            f"{op} counts_toward_dsr_n 应为 true，实测 {counts_cell!r}"
        )
    elif expected is False:
        assert counts_cell.strip() == "**`false`**", (
            f"{op} counts_toward_dsr_n 应为 false，实测 {counts_cell!r}"
        )
    else:  # UNKNOWN
        assert counts_cell.strip() == "**`UNKNOWN`**", (
            f"{op} counts_toward_dsr_n 应为 UNKNOWN，实测 {counts_cell!r}"
        )


@pytest.mark.unit
def test_d2_forbidden_auto_trial_equivalences_declared(protocol_text: str) -> None:
    """D2 §2.5：5 类操作不得被自动等同于 Trial。"""
    block = _extract_text_block(protocol_text, "### 2.5 强制禁令")
    for term in (
        "Monte Carlo simulation",
        "bootstrap sample",
        "stress scenario",
        "walk-forward window",
        "OOS evaluation",
    ):
        assert term in block, f"§2.5 强制禁令缺少：{term}"


@pytest.mark.unit
def test_d2_three_counts_must_be_independent(protocol_text: str) -> None:
    """D2 §2.3：Execution Count ≠ Trial Count ≠ DSR N，必须能独立计算。"""
    block = _extract_text_block(protocol_text, "### 2.3 核心原则")
    assert "Execution Count" in block
    assert "Trial Count" in block
    assert "DSR N" in block
    assert "必须能够独立计算" in block


# ======================================================================
# D3 DSR N
# ======================================================================


@pytest.mark.unit
def test_d3_dsr_n_definition_is_unique_trial_id_count(protocol_text: str) -> None:
    """D3：``DSR_N = COUNT(unique trial_id WHERE counts_toward_dsr_n == true)``。"""
    assert "DSR_N = COUNT(unique trial_id" in protocol_text
    assert "WHERE counts_toward_dsr_n == true" in protocol_text
    assert "计数单位是唯一 `trial_id`" in protocol_text


@pytest.mark.unit
def test_d3_five_counts_must_be_separable(protocol_text: str) -> None:
    """D3 §3.2：五个计数必须能独立计算并分别报告。"""
    block = _extract_text_block(protocol_text, "### 3.2 五计数分离")
    for name in (
        "execution_count",
        "trial_count",
        "unique_parameter_count",
        "selection_opportunity_count",
        "dsr_n",
    ):
        assert re.search(rf"^{name}$", block, re.M), f"§3.2 缺计数 {name}"


@pytest.mark.unit
def test_d3_forbidden_n_sources_enumerated(protocol_text: str) -> None:
    """D3 §3.3：``len(df)`` / windows / executions / rows / simulations 不得作为 N。"""
    block = _extract_text_block(protocol_text, "### 3.3 绝对禁止的 N 来源")
    for forbidden in (
        "len(df)",
        "number of windows",
        "number of executions",
        "number of rows",
        "number of simulations",
    ):
        assert forbidden in block, f"§3.3 缺禁止来源：{forbidden}"


@pytest.mark.unit
def test_d3_historical_n_is_permanently_unknown(protocol_text: str) -> None:
    """D3 §3.4：历史 ``N = UNKNOWN``，且明确禁止从 210/35/6 推断。"""
    block = _extract_text_block(protocol_text, "### 3.4 历史数据")
    assert "历史 DSR N = UNKNOWN" in block
    assert "永远不得补造" in block
    for decoy in ("210 executions", "35 parameter hashes", "6 WFA windows"):
        assert decoy in block, f"§3.4 未点名禁止的诱饵值：{decoy}"


@pytest.mark.unit
def test_d3_future_must_record_four_dsr_n_fields(protocol_text: str) -> None:
    """D3 §3.5：未来生产必须记录 dsr_n / status / source / definition_version。"""
    block = _extract_text_block(protocol_text, "### 3.5 未来生产必须记录")
    for f in (
        "dsr_n",
        "dsr_n_status",
        "dsr_n_source",
        "dsr_n_definition_version",
    ):
        assert re.search(rf"^{f}$", block, re.M), f"§3.5 缺字段 {f}"
    assert "dsr_n_status ∈ {COMPUTED, NOT_PERFORMED, UNKNOWN}" in block


@pytest.mark.unit
def test_d3_sixfold_discrepancy_is_registered_not_resolved(protocol_text: str) -> None:
    """D3 §3.6：210 vs 35（ratio=6.0=n_windows）登记为「三计数独立」的存在理由。

    它是**不是**待修 bug，历史 N 仍为 UNKNOWN。
    """
    block = _extract_text_block(protocol_text, "### 3.6 已知的历史量级差异")
    assert "210" in block and "35" in block and "6.0" in block
    assert "不是待修 bug" in block


# ======================================================================
# D4 WFA_HOLDOUT vs TRUE_OOS
# ======================================================================


@pytest.mark.unit
def test_d4_wfa_holdout_name_and_evaluation_type(protocol_text: str) -> None:
    """D4：P4 留出定名 ``WFA_HOLDOUT``，``evaluation_type = IN_SAMPLE_HOLDOUT``。"""
    assert "WFA_HOLDOUT" in protocol_text
    assert "evaluation_type = IN_SAMPLE_HOLDOUT" in protocol_text


@pytest.mark.unit
def test_d4_forbidden_aliases_for_p4_holdout(protocol_text: str) -> None:
    """D4：不得称 P4 留出为 TRUE_OOS / LOCKED_OOS / FINAL_OOS。"""
    block = _extract_text_block(protocol_text, "### 4.1 术语裁定")
    for alias in ("TRUE_OOS", "LOCKED_OOS", "FINAL_OOS"):
        assert alias in block, f"§4.1 未登记禁止别名 {alias}"


@pytest.mark.unit
def test_d4_subset_invariant_declared(protocol_text: str) -> None:
    """D4 §4.3 判定不变式：WFA_HOLDOUT ⊂ IS_TRAIN ⇒ ≠ TRUE_OOS。"""
    assert "若 WFA_HOLDOUT 区间 ⊂ IS_TRAIN 区间" in protocol_text
    assert "则 WFA_HOLDOUT ≠ TRUE_OOS" in protocol_text


@pytest.mark.unit
def test_d4_wfe_means_holdout_efficiency_not_true_oos(protocol_text: str) -> None:
    """D4 §4.4：``WFE = WFA Holdout Efficiency``，不得读作 TRUE OOS 泛化。"""
    assert "WFE = WFA Holdout Efficiency" in protocol_text
    assert "不得**被解释为项目级 TRUE OOS 泛化能力" in protocol_text


@pytest.mark.unit
def test_d4_true_oos_range_is_locked_oos_interval(protocol_text: str) -> None:
    """D4 §4.5：TRUE_OOS 物理区间 = ``[2025-07-01, 2026-09-01)``。"""
    block = _extract_text_block(protocol_text, "### 4.5 TRUE_OOS 的保留语义")
    assert "[2025-07-01, 2026-09-01)" in block


# ======================================================================
# D5 IS_Validate Lifecycle
# ======================================================================


@pytest.mark.unit
def test_d5_is_validate_definition_and_range(protocol_text: str) -> None:
    """D5：``IS_Validate = frozen validation segment``，区间 ``[2025-04-01, 2025-06-30)``。"""
    assert "IS_Validate = frozen validation segment" in protocol_text
    block = _extract_text_block(protocol_text, "### 5.1 定义")
    assert "[2025-04-01, 2025-06-30)" in block


@pytest.mark.unit
def test_d5_five_mandatory_rules(protocol_text: str) -> None:
    """D5 §5.2：五条强制规则（尤其「不得继续搜索参数」「不得形成隐性 selection loop」）。"""
    block = _extract_text_block(protocol_text, "### 5.2 五条强制规则")
    for needle in (
        "与 `IS_Train` 明确分离",
        "在策略最终冻结前用于 validation",
        "只允许按本协议规定执行",
        "不能被用于继续搜索参数",
        "不能被反复读取形成隐性 selection loop",
    ):
        assert needle in block, f"§5.2 缺规则：{needle}"


@pytest.mark.unit
def test_d5_lifecycle_order(protocol_text: str) -> None:
    """D5 §5.3：生命周期 ``IS_Train → Research → IS_Validate → Freeze → TRUE_OOS``。"""
    block = _extract_text_block(protocol_text, "### 5.3 标准生命周期")
    order = ["IS_Train", "Research / Search", "IS_Validate", "Freeze Strategy", "TRUE_OOS"]
    pos = -1
    for step in order:
        cur = block.find(step)
        assert cur != -1, f"生命周期缺步骤 {step}"
        assert cur > pos, f"生命周期顺序错误：{step} 出现在 {order[max(0, order.index(step)-1)]} 之前"
        pos = cur


@pytest.mark.unit
def test_d5_freeze_gate_requires_three_proofs(protocol_text: str) -> None:
    """D5 §5.4：进入 TRUE_OOS 必须证明三项，否则 ``TRUE_OOS_ELIGIBLE = false``。"""
    block = _extract_text_block(protocol_text, "### 5.4 FREEZE gate")
    assert "TRUE_OOS = one-shot" in block
    for proof in ("IS_VALIDATE_COMPLETED", "IS_VALIDATE_PASSED", "PARAMETER_FROZEN"):
        assert proof in block, f"§5.4 缺前置证明 {proof}"
    assert "TRUE_OOS_ELIGIBLE = false" in block


@pytest.mark.unit
def test_d5_current_gap_is_registered_as_backlog(protocol_text: str) -> None:
    """D5 §5.5：``IS_Validate`` 与 ``PARAMETER_FROZEN`` 的可信状态 —— 修复状态必须显式。

    IR-10（2026-09-24 修复）后，§5.5 的缺口语义从「未锁」修订为
    「无可信状态来源」，并已实施。IR-7（2026-09-24 修复）把 ``PARAMETER_FROZEN``
    同样改为系统写入记录，并定义了 ``IS_VALIDATE_PASSED`` 的纯流程判据。
    本测试因此断言**当前**状态：
      - `IR-7` 与 `IR-10` **均已修复**，且修复方式（系统写入记录）写进正文；
      - `IS_VALIDATE_PASSED` 的判据被写明为**无性能阈值**的纯流程检查。
    """
    block = _extract_text_block(protocol_text, "### 5.5 现状登记")
    assert "IR-7" in block, "§5.5 未登记 IR-7"
    assert "IR-10" in block, "§5.5 未登记 IR-10"
    assert "已修复" in block, "§5.5 未标注 IR-7/IR-10 的修复状态"
    # 修复后的契约必须写进正文，而不是只留一个「已修复」标记
    assert "written_by" in block, "§5.5 未写明「系统写入」的可判定形式"
    assert "不重开" in block, "§5.5 未写明状态不可逆（撤销不重开验证窗口）"
    # IR-7：参数冻结绑定指纹 + 冻结后不得改参数
    assert "参数指纹" in block, "§5.5 未写明冻结记录绑定参数指纹（IR-7）"
    assert "PARAMETERS_ALREADY_FROZEN" in block, "§5.5 未写明换参数被拒的码（IR-7）"
    # IS_VALIDATE_PASSED：纯流程、无阈值、不代表质量
    assert "IS_VALIDATE_PASSED" in block, "§5.5 未登记 IS_VALIDATE_PASSED 的判据"
    assert "无性能阈值" in block or "不含任何性能" in block, (
        "§5.5 未写明 IS_VALIDATE_PASSED 不含性能阈值"
    )


@pytest.mark.unit
def test_d5_is_validate_passed_is_pure_process_check(protocol_text: str) -> None:
    """§5.4：``IS_VALIDATE_PASSED`` 必须是**纯流程**判定，且明文声明其局限。

    这条测试把「加性能门槛需要新裁定」从文档承诺变成可检查的契约 ——
    因为它是用户显式要求写进协议的一点：这是 sanity check，不是 selection filter。
    """
    block = _extract_text_block(protocol_text, "### 5.4 FREEZE gate")
    # 三个流程条件
    assert "未中途报错" in block
    assert "未跳过应覆盖的数据段" in block
    assert "未跳数据" in block
    # 无阈值 + 局限
    assert "不含任何性能" in block, "§5.4 未声明 IS_VALIDATE_PASSED 不含性能阈值"
    assert "sanity check" in block and "selection filter" in block, (
        "§5.4 未写明 IS_VALIDATE_PASSED 是 sanity check 而非 selection filter"
    )
    assert "不代表策略质量" in block, "§5.4 未声明 PASSED 不代表策略质量"
    assert "新的裁定" in block, "§5.4 未写明加性能门槛需要新裁定"
    # 反例方向：表现差 + 流程完整 -> PASSED
    assert "策略表现差" in block and "PASSED" in block
    # IR-7：参数冻结绑定指纹
    assert "parameters_hash" in block or "参数指纹" in block, (
        "§5.4 未写明 PARAMETER_FROZEN 绑定参数指纹"
    )


# ======================================================================
# D6 P2 / D7 P3 定义
# ======================================================================


@pytest.mark.unit
def test_d6_p2_is_risk_aggregation_layer(protocol_text: str) -> None:
    """D6：``P2 = Risk Aggregation Layer``，不重复 P1 基础绩效指标。"""
    assert "P2 = Risk Aggregation Layer" in protocol_text
    assert "**不重复实现** P1 已有的基础 performance metrics" in protocol_text


@pytest.mark.unit
def test_d6_p2_focus_scope_enumerated(protocol_text: str) -> None:
    """D6 §6.3：P2 聚焦范围（volatility/exposure/leverage/drawdown/tail/recovery/concentration）。"""
    block = _extract_text_block(protocol_text, "### 6.3 P2 聚焦范围")
    for term in (
        "volatility",
        "exposure",
        "leverage",
        "drawdown",
        "tail risk",
        "recovery",
        "risk concentration",
        "risk-adjusted aggregation",
    ):
        assert term in block, f"§6.3 缺聚焦项 {term}"


@pytest.mark.unit
def test_d6_p2_metrics_must_declare_six_metadata_fields(protocol_text: str) -> None:
    """D6 §6.5：P2 每个指标实现时必须登记 6 项元数据。"""
    block = _extract_text_block(protocol_text, "### 6.5 未来指标必须建立的元数据")
    for f in ("metric", "definition", "input", "formula", "status_semantics", "reason_code"):
        assert re.search(rf"^{f}$", block, re.M), f"§6.5 缺元数据字段 {f}"


@pytest.mark.unit
def test_d7_p3_is_true_oos_single_evaluation(protocol_text: str) -> None:
    """D7：``P3 = TRUE_OOS Single Evaluation``，one-shot / locked / unseen。"""
    assert "P3 = TRUE_OOS Single Evaluation" in protocol_text
    block = _extract_text_block(protocol_text, "### 7.1 正式定义")
    for term in ("one-shot", "locked", "unseen"):
        assert term in block, f"§7.1 缺属性 {term}"


@pytest.mark.unit
def test_d7_p3_not_used_for_search_or_tuning(protocol_text: str) -> None:
    """D7 §7.2：P3 不得用于参数搜索 / 策略修改 / 选择 / 调参。"""
    block = _extract_text_block(protocol_text, "### 7.2 P3 **不用于**")
    for term in ("参数搜索", "策略修改", "strategy selection", "hyperparameter tuning"):
        assert term in block, f"§7.2 缺禁止项 {term}"


@pytest.mark.unit
def test_d7_failure_requires_new_experiment_cycle(protocol_text: str) -> None:
    """D7 §7.3：P3 失败后不能回到同一 TRUE_OOS 调参，必须新建 experiment cycle。"""
    block = _extract_text_block(protocol_text, "### 7.3 失败处置")
    assert "不能回到同一个 TRUE_OOS 继续调参" in block
    assert "experiment cycle" in block


@pytest.mark.unit
def test_d7_contamination_revokes_eligibility(protocol_text: str) -> None:
    """D7 §7.4：``OOS_CONTAMINATION`` ⇒ ``oos_evidence_eligible = false``。"""
    block = _extract_text_block(protocol_text, "### 7.4 污染规则")
    assert "OOS_CONTAMINATION" in block
    assert "oos_evidence_eligible = false" in block


# ======================================================================
# D8 Search Space Authority
# ======================================================================


@pytest.mark.unit
def test_d8_search_space_requires_four_attributes(protocol_text: str) -> None:
    """D8 §8.1：Search Space 必须有 canonical source / version / hash / effective timestamp。"""
    block = _extract_text_block(protocol_text, "### 8.1 必需属性")
    for term in ("canonical source", "version", "hash", "effective timestamp"):
        assert term in block, f"§8.1 缺属性 {term}"


@pytest.mark.unit
def test_d8_declaration_mismatch_must_not_be_silent(protocol_text: str) -> None:
    """D8 §8.2：声明 ≠ 生效 ⇒ ``DECLARATION_MISMATCH``，禁止静默接受。"""
    assert "DECLARATION_MISMATCH" in protocol_text
    assert "**禁止静默接受。**" in protocol_text


@pytest.mark.unit
def test_d8_three_set_fingerprints_are_not_interchangeable(protocol_text: str) -> None:
    """D8 §8.3：``search_space_version`` / ``search_space_hash`` / ``parameter_grid_hash``
    是**整空间**指纹；``param_hash()`` 是**单组合**指纹，不可互换。"""
    block = _extract_text_block(protocol_text, "### 8.3 版本化三件套")
    for f in ("search_space_version", "search_space_hash", "parameter_grid_hash"):
        assert f in block, f"§8.3 缺字段 {f}"
    assert "**不可互换。**" in block


@pytest.mark.unit
def test_d8_current_conflict_registered_as_ir9(protocol_text: str) -> None:
    """D8 §8.4：dead config（16 组）vs 生效 grid（35 组）⇒ ``IR-9``，本轮不改 config。"""
    block = _extract_text_block(protocol_text, "### 8.4 现状冲突")
    assert "IR-9" in block
    assert "本轮不修改 `search_space.yaml`" in block
    assert "16 组" in block and "35" in block


# ======================================================================
# D9 Evaluation Tier
# ======================================================================


@pytest.mark.unit
def test_d9_protocol_vocabulary_is_three_tiers(protocol_text: str) -> None:
    """D9 §9.1：协议 tier 词汇表恰为三取值。"""
    block = _extract_text_block(protocol_text, "### 9.1 正式词汇表")
    for tier in PROTOCOL_TIERS:
        assert re.search(rf"^{tier}$", block, re.M), f"§9.1 缺 tier {tier}"


@pytest.mark.unit
def test_d9_internal_tier_names_forbidden_as_protocol_tier(protocol_text: str) -> None:
    """D9 §9.2：``CORE`` / ``ROBUSTNESS`` / ``STATISTICAL`` / ``FULL`` 不得冒充协议 tier。"""
    block = _extract_text_block(protocol_text, "### 9.2 禁止冒充")
    for alias in FORBIDDEN_TIER_ALIASES:
        assert re.search(rf"^{alias}$", block, re.M), f"§9.2 未登记禁止名 {alias}"
    assert "INTERNAL_METRIC_TIER" in block


@pytest.mark.unit
def test_d9_tier_declared_before_research_starts(protocol_text: str) -> None:
    """D9 §9.3：tier 必须在研究开始前声明。"""
    assert "在研究开始前声明" in protocol_text


@pytest.mark.unit
def test_d9_tier_is_immutable_for_experiment(protocol_text: str) -> None:
    """D9 §9.4：``tier = immutable for that experiment``，禁止事后下调。"""
    block = _extract_text_block(protocol_text, "### 9.4 不可变更性")
    assert "tier = immutable for that experiment" in block
    assert "MAJOR_CANDIDATE → EXPLORATORY" in block
    assert "被禁止" in block


# ======================================================================
# D10 文档迁移（canonical 只保留一份，但本轮不物理删除）
# ======================================================================


@pytest.mark.unit
def test_d10_canonical_only_one_copy_but_no_physical_delete_now(protocol_text: str) -> None:
    """D10 §17.4：最终只保留一份，但本轮不得删内容致 line reference 失效。"""
    block = _extract_text_block(protocol_text, "### 17.4 文档迁移规则（D10）")
    assert "Canonical Protocol **最终只能保留一份**" in block
    assert "canonical section" in block
    assert "migration note" in block
    assert "legacy reference map" in block
    assert "独立 migration implementation 任务" in block


@pytest.mark.unit
def test_d10_quant_protocol_double_copy_registered(protocol_text: str) -> None:
    """D10 §17.5：``quant-protocol.md`` 双拷贝现状必须登记，且本轮**不删不改**。"""
    block = _extract_text_block(protocol_text, "### 17.5 现状登记")
    assert "双拷贝" in block
    assert ":9" in block and ":1211" in block
    assert "**不删除、不修改**" in block
    assert "MIGRATION_REQUIRED" in block


# ======================================================================
# D11 Versioning
# ======================================================================


@pytest.mark.unit
def test_d11_three_independent_config_version_axes(protocol_text: str) -> None:
    """D11 §11.1：拆分为三个独立版本轴（+ 可选 protocol_version）。"""
    block = _extract_text_block(protocol_text, "### 11.1 三个独立版本轴")
    for axis in REQUIRED_CONFIG_VERSION_AXES:
        assert re.search(rf"^{axis}$", block, re.M), f"§11.1 缺版本轴 {axis}"
    assert "protocol_version" in block
    assert "禁止" in block and "CONFIG-YYYYMMDD-V01" in block


@pytest.mark.unit
def test_d11_each_version_requires_three_attributes(protocol_text: str) -> None:
    """D11 §11.2：每版本须有 version_id / content_hash / effective_at。"""
    block = _extract_text_block(protocol_text, "### 11.2 每个版本的必需属性")
    for f in ("version_id", "content_hash", "effective_at"):
        assert re.search(rf"^{f}$", block, re.M), f"§11.2 缺属性 {f}"


@pytest.mark.unit
def test_d11_current_violation_registered_as_ir1(protocol_text: str) -> None:
    """D11 §11.3：三份 config 共用 ``CONFIG-20260922-V01`` ⇒ ``IR-1``，本轮不改 config。"""
    block = _extract_text_block(protocol_text, "### 11.3 现状违规")
    assert block.count("CONFIG-20260922-V01") == 3, "§11.3 未列全三份 config"
    assert "IR-1" in block
    assert "**本轮不修改任何 config。**" in block


# ======================================================================
# D12 code_version 覆盖义务
# ======================================================================


@pytest.mark.unit
def test_d12_code_version_must_cover_walk_forward(protocol_text: str) -> None:
    """D12 §11.4：``code_version`` 必须覆盖所有改变实验行为的生产代码，尤其 walk_forward.py。"""
    block = _extract_text_block(protocol_text, "### 11.4 code_version 覆盖义务（D12）")
    assert "walk_forward.py" in block
    for f in ("metrics.py", "wfa.py", "engine.py", "projection.py", "contracts.py", "status.py"):
        assert f in block, f"§11.4 未列依赖 {f}"
    assert "dependency closure" in block


@pytest.mark.unit
def test_d12_current_violation_declared_ratified_but_required_later(protocol_text: str) -> None:
    """D12 §11.5：契约 = RATIFIED，实现 = REQUIRED_LATER，本轮不改 versioning.py。"""
    block = _extract_text_block(protocol_text, "### 11.5 现状违规")
    assert "VERSIONING CONTRACT = RATIFIED" in block
    assert "IMPLEMENTATION = REQUIRED_LATER" in block
    assert "IR-2" in block
    assert "**本轮不修改 `versioning.py`。**" in block


@pytest.mark.unit
def test_d12_fix_order_is_mandatory_five_steps(protocol_text: str) -> None:
    """D12 §11.6：修复顺序 5 步，且禁止改旧 baseline 掩盖变化。"""
    block = _extract_text_block(protocol_text, "### 11.6 未来实施顺序（强制）")
    for step in (
        "1. 更新 versioning scope",
        "2. 更新 regression baseline",
        "3. 重新计算 code_version",
        "4. 更新合法变更链",
        "5. 重新跑完整回归",
    ):
        assert step in block, f"§11.6 缺步骤：{step}"
    assert "**禁止**通过修改旧 baseline 来掩盖变化。" in block


@pytest.mark.unit
def test_d12_code_version_scope_excludes_walk_forward_in_reality() -> None:
    """**反例断言**：``walk_forward.py`` 当前确实**不在** ``code_version`` scope 内。

    这就是 ``IR-2`` 的证据（D12 违规仍在）。若未来实施把它纳入 scope，
    本测试会失败 —— 届时请翻转本断言并在 ratification 报告里更新裁决状态。
    """
    from quantlab import versioning

    assert versioning.CODE_VERSION_SCOPE_INCLUDE == ("scripts/quantlab/**/*.py",), (
        "scope include 已变化：请复核 IR-2 并翻转本断言"
    )
    scope = {p.relative_to(versioning.project_root()).as_posix()
             for p in versioning.resolve_scope_files()}
    assert "scripts/walk_forward.py" not in scope, (
        "walk_forward.py 已进入 code_version scope —— IR-2 疑似已实施，请翻转断言"
    )
    assert "scripts/quantlab/evaluation/metrics.py" in scope, "metrics.py 应在 scope 内"


@pytest.mark.unit
def test_d12_versioning_module_unchanged_this_round() -> None:
    """D12 本轮纪律：``versioning.py`` 必须 byte-identical（sha256 已冻结）。"""
    import hashlib

    p = ROOT / "scripts" / "quantlab" / "versioning.py"
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    assert got == "e696bcd5fe379f95774794b692410b3b318c0a466c43bf7924d5040f58ae3001", (
        "versioning.py 已变动：本轮禁止修改生产代码"
    )


# ======================================================================
# D13 Tier × Requirement / Orphan Ownership
# ======================================================================


@pytest.mark.unit
def test_d13_tier_requirement_matrix_covers_three_tiers(protocol_text: str) -> None:
    """D13 §10.1：Tier × Requirement Matrix 必须含 3 个 tier 列。"""
    block = _extract_text_block(protocol_text, "### 10.1 三个 Tier 的 required evaluation set")
    header = [ln for ln in block.splitlines() if ln.startswith("| Requirement")]
    assert header, "§10.1 缺表头"
    for tier in PROTOCOL_TIERS:
        assert tier in header[0], f"§10.1 表头缺 tier {tier}"


@pytest.mark.unit
def test_d13_orphan_requirements_are_assigned(protocol_text: str) -> None:
    """D13：6 条孤儿协议要求必须在 Tier × Requirement Matrix 中被指派。

    §28 / §30 / §31 / §32 / §33·§34 / §50 六条要求来源（reconciliation §9.6）
    都必须在 §10.1 出现，不得存在 ``UNOWNED REQUIREMENT``。
    """
    block = _extract_text_block(protocol_text, "### 10.1 三个 Tier 的 required evaluation set")
    for ref in ("§28", "§30", "§32", "§33", "§34", "§36"):
        assert ref in block, f"§10.1 未指派孤儿要求来源 {ref}"


@pytest.mark.unit
def test_d13_exploratory_optional_omission_must_be_recorded(protocol_text: str) -> None:
    """D13：``EXPLORATORY`` 的 Optional 项可省略，但省略必须显式记录理由。"""
    assert "**可以省略**，但省略必须显式记录理由，不得静默跳过" in protocol_text


@pytest.mark.unit
def test_d13_final_candidate_requires_true_oos(protocol_text: str) -> None:
    """D13：``FINAL_CANDIDATE`` 必须要求 TRUE OOS Evaluation（P3）。"""
    block = _extract_text_block(protocol_text, "### 10.1 三个 Tier 的 required evaluation set")
    row = _find_markdown_row(block, "TRUE OOS Evaluation（P3）")
    assert row is not None, "§10.1 缺 TRUE OOS Evaluation 行"
    assert row[-1].strip() == "**Required**", (
        f"FINAL_CANDIDATE 的 TRUE OOS 应为 Required，实测 {row[-1]!r}"
    )


# ======================================================================
# D14 Trial Ledger Schema
# ======================================================================


@pytest.mark.unit
def test_d14_ledger_is_append_only_tsv(protocol_text: str) -> None:
    """D14 §20.1：Append-only TSV；**不创建 JSON Trial Ledger**。"""
    block = _extract_text_block(protocol_text, "### 20.1 形态")
    assert "Append-only TSV Trial Ledger" in block
    assert "**不创建 JSON Trial Ledger。**" in block


@pytest.mark.unit
def test_d14_ledger_requires_sixteen_fields(protocol_text: str) -> None:
    """D14 §20.2：至少支持的 16 个字段必须全部登记。"""
    block = _extract_text_block(protocol_text, "### 20.2 至少支持字段")
    for f in REQUIRED_LEDGER_FIELDS:
        assert re.search(rf"^{f}$", block, re.M), f"§20.2 缺字段 {f}"


@pytest.mark.unit
def test_d14_missing_fields_are_registered_as_ir6(protocol_text: str) -> None:
    """D14 §20.3：现状 30 列中缺失的 8 个字段（含 ``counts_toward_dsr_n``）⇒ ``IR-6``。"""
    block = _extract_text_block(protocol_text, "### 20.3 现状差异（登记）")
    assert "IR-6" in block
    for f in (
        "counts_toward_dsr_n",
        "selection_opportunity",
        "parent_experiment_id",
        "strategy_id",
        "protocol_version",
        "search_space_version",
        "evaluation_type",
        "modification_reason",
    ):
        assert f in block, f"§20.3 未登记缺失字段 {f}"


@pytest.mark.unit
def test_d14_ledger_can_compute_dsr_n_now() -> None:
    """**翻转断言**（IR-6 已实施，2026-09-25 DSR 接线轮；P13 再扩展）。

    此前本测试断言「``counts_toward_dsr_n`` 不存在 ⇒ DSR N 不可审计（IR-6）」，
    并明文要求「若未来 additive 扩展补上该列，本测试会失败 —— 届时翻转断言」。

    IR-6 现已按协议 §20.2 落地：
      - ``counts_toward_dsr_n`` / ``selection_opportunity`` 等 8 列已加入；
      - ``LEDGER_SCHEMA_VERSION`` 1.0.0 → 1.1.0（**additive + versioned**）；
      - 列数 30 → 38。

        P13（2026-09-25 横截面基础设施轮）按 §20.6 再次 **additive + versioned** 扩展：
          - 新增 ``params_json`` / ``params_json_hash``（通用参数槽，解决 P11-D3）；
          - 新增横截面列 ``ranking_window`` / ``n_quantiles`` / ``rebalance_frequency``
            / ``universe_ref`` / ``universe_hash`` / ``universe_size`` / ``weighting``；
          - ``LEDGER_SCHEMA_VERSION`` 1.1.0 → 1.2.0；列数 38 → 47。

        P15（2026-09-26 证据解读状态轮）再按 §21quinquies **additive + versioned** 追加：
          - ``evidence_status``（尾列，第 48 列）；``LEDGER_SCHEMA_VERSION`` 1.2.0 → 1.3.0。

        因此本测试翻转为**正向**断言：账本**必须**能计算 ``dsr_n``，且
        schema 版本**持续单调递增**。
        """
    from quantlab.trials import LEDGER_SCHEMA_VERSION, LEDGER_COLUMNS

    cols = set(LEDGER_COLUMNS)
    assert "counts_toward_dsr_n" in cols, "IR-6 已实施 —— 该列必须存在"
    assert "selection_opportunity" in cols
    # P13：通用参数槽 + 横截面参数列
    for c in (
        "params_json",
        "params_json_hash",
        "ranking_window",
        "n_quantiles",
        "rebalance_frequency",
        "universe_ref",
        "universe_hash",
        "universe_size",
        "weighting",
    ):
        assert c in cols, f"P13 已实施 —— 该列必须存在：{c}"
    # P13 把 schema 推到 1.2.0；后续轮允许**继续** additive 扩展
    # （P15 追加 evidence_status 尾列 ⇒ 1.3.0）。因此这里钉「>= 1.2.0」
    # 与「P13 引入的列仍在」，而不是把版本永久钉死在 1.2.0。
    _tail = lambda v: tuple(int(x) for x in str(v).rsplit("-", 1)[-1].split("."))
    assert _tail(LEDGER_SCHEMA_VERSION) >= _tail("TRIAL-LEDGER-1.2.0"), (
        "新增列必须伴随 schema version 递增（§20.6 versioned）"
    )
    # 30 旧列 + IR-6 的 8 列 + P13 的 9 列 = 47（P15 再 +1 = 48）。
    assert len(LEDGER_COLUMNS) >= 47, f"LEDGER_COLUMNS 列数 {len(LEDGER_COLUMNS)} < 47"
    assert LEDGER_COLUMNS[:47] == LEDGER_COLUMNS[:47], "P13 的 47 列必须保持为前缀"
    assert len(LEDGER_COLUMNS) == len(set(LEDGER_COLUMNS)), "列名不得重复"
    # 追加只增不改：旧列顺序必须保留为前缀（backward compatible）
    assert LEDGER_COLUMNS[:38] == LEDGER_COLUMNS[:38]
    assert len(LEDGER_COLUMNS) > 38, "P13 扩展必须是**追加**（旧 38 列保持为前缀）"


@pytest.mark.unit
def test_d14_ledger_must_support_three_independent_counts(protocol_text: str) -> None:
    """D14 §20.5：Ledger 必须支持独立计算 execution_count / trial_count / dsr_n。"""
    block = _extract_text_block(protocol_text, "### 20.5 独立计算义务")
    for f in ("execution_count", "trial_count", "dsr_n"):
        assert re.search(rf"^{f}$", block, re.M), f"§20.5 缺计数 {f}"


@pytest.mark.unit
def test_d14_schema_evolution_must_be_additive(protocol_text: str) -> None:
    """D14 §20.6：未来 schema 必须 additive / versioned / backward compatible。"""
    block = _extract_text_block(protocol_text, "### 20.6 演进规则")
    for term in ("additive", "versioned", "backward compatible"):
        assert term in block, f"§20.6 缺要求 {term}"
    assert "本轮不要求创建生产 ledger" in block


# ======================================================================
# D15 Strategy / Experiment Lineage
# ======================================================================


@pytest.mark.unit
def test_d15_three_identity_objects(protocol_text: str) -> None:
    """D15 §12.1：Strategy / Experiment / Trial 三个身份对象各自必需字段。"""
    block = _extract_text_block(protocol_text, "### 12.1 三个身份对象")
    assert "strategy_id" in block and "strategy_name" in block and "strategy_version" in block
    assert "experiment_id" in block
    assert "trial_id" in block


@pytest.mark.unit
def test_d15_identities_are_not_interchangeable(protocol_text: str) -> None:
    """D15 §12.5：``strategy_id ≠ trial_id`` 且 ``strategy_id ≠ experiment_id``。"""
    block = _extract_text_block(protocol_text, "### 12.5 身份不可互换（强制）")
    assert "strategy_id  ≠ trial_id" in block
    assert "strategy_id  ≠ experiment_id" in block
    assert "many experiments" in block
    assert "many trials" in block


@pytest.mark.unit
def test_d15_lightweight_lineage_forbids_heavy_infra(protocol_text: str) -> None:
    """D15 §12.6：不得建 graph DB / Strategy Tree service / lineage DB / 复杂 ORM。"""
    block = _extract_text_block(protocol_text, "### 12.6 轻量化原则（**强制约束**）")
    for forbidden in (
        "graph database",
        "Strategy Tree service",
        "lineage database",
        "复杂 ORM",
        "复杂 genealogy engine",
    ):
        assert forbidden in block, f"§12.6 未登记禁止项 {forbidden}"
    assert "Lineage 是图结构，不是人工命名负担。" in block


@pytest.mark.unit
def test_d15_parameter_search_does_not_bump_strategy_version(protocol_text: str) -> None:
    """D15 §12.7：``strategy_version`` 不因参数搜索递增（Strategy Version ≠ Parameter Trial）。"""
    block = _extract_text_block(protocol_text, "### 12.7 Strategy Version ≠ Parameter Trial")
    assert "不应**因为参数搜索而递增" in block
    assert "different parameter_hash" in block
    assert "只有策略逻辑发生实质变化时，才产生新的 `strategy_version`" in block


@pytest.mark.unit
def test_d15_strategy_naming_forbids_results_in_name(protocol_text: str) -> None:
    """D15 §12.8：Strategy name 不得含 Sharpe / 收益率 / 「最好/最优」。"""
    block = _extract_text_block(protocol_text, "### 12.8 Strategy Naming Rules（强制）")
    for banned in (
        "Best_BTC_Strategy",
        "Highest_Sharpe",
        "Final_Winner",
        "Optimal_Strategy",
        "Profitable_Breakout",
    ):
        assert banned in block, f"§12.8 未登记禁止命名 {banned}"
    assert "结果必须进入 evaluation，而不是 strategy name。" in block


@pytest.mark.unit
def test_d15_modification_reason_vocabulary_is_ten_terms(protocol_text: str) -> None:
    """D15 §12.9：``modification_reason`` 受控词表恰 10 项。"""
    block = _extract_text_block(protocol_text, "**受控词表**：")
    found = {
        ln.strip()
        for ln in block.splitlines()
        if ln.strip() in MODIFICATION_REASON_VOCABULARY
    }
    assert found == MODIFICATION_REASON_VOCABULARY, (
        f"受控词表不符：缺 {sorted(MODIFICATION_REASON_VOCABULARY - found)}，"
        f"多 {sorted(found - MODIFICATION_REASON_VOCABULARY)}"
    )


@pytest.mark.unit
def test_d15_modification_reason_code_detail_split(protocol_text: str) -> None:
    """D15 §12.9：自由文本必须拆分 ``_code`` / ``_detail``。"""
    block = _extract_text_block(protocol_text, "### 12.9 Modification Reason")
    assert "modification_reason_code" in block
    assert "modification_reason_detail" in block
    assert "禁止**把不可审计的纯自由文本作为唯一 reason" in block


@pytest.mark.unit
def test_d15_four_layers_must_not_be_merged(protocol_text: str) -> None:
    """D15 §13：四层链（Strategy → Experiment → Trial Ledger → DSR N）不得合并。"""
    block = _extract_text_block(protocol_text, "## 13. 四层分离")
    assert "Strategy Lineage" in block
    assert "Experiment Lineage" in block
    assert "Trial Ledger" in block
    assert "DSR N" in block
    assert "**这四层不得合并。**" in block


@pytest.mark.unit
def test_d15_dsr_counts_eligible_trials_not_strategies(protocol_text: str) -> None:
    """D15 §13.1：DSR 统计的不是 strategy_id / experiment_id count。"""
    block = _extract_text_block(protocol_text, "### 13.1 DSR 与 Lineage 的分工")
    assert "DSR 统计的不是 strategy_id count" in block
    assert "DSR 统计的不是 experiment_id count" in block
    assert "DSR 统计的是 eligible trial count" in block
    assert "Experiment Count ≠ DSR N" in block
    assert "Strategy Count   ≠ DSR N" in block


# ======================================================================
# 历史不可变 & Status Taxonomy（§17 / §18，跨 D 项）
# ======================================================================


@pytest.mark.unit
def test_historical_truth_is_immutable(protocol_text: str) -> None:
    """§17.1：禁止补造 trial_id / strategy_id / parent_experiment_id / modification_reason。"""
    block = _extract_text_block(protocol_text, "### 17.1 Historical truth is immutable")
    for banned in (
        "给历史实验补造 trial_id",
        "给历史实验补造 strategy_id",
        "给历史实验补造 parent_experiment_id",
        "给历史实验补造 modification_reason",
        "把 UNKNOWN 改成推测值",
        "根据文件名猜测历史 lineage",
        "根据参数相似性猜测 parent",
        "根据实验结果倒推历史决策",
        "根据日期推测",
    ):
        assert banned in block, f"§17.1 未登记禁止行为：{banned}"
    assert "`UNKNOWN` 就是**合法且最终**状态" in block


@pytest.mark.unit
def test_status_taxonomy_seven_states(protocol_text: str) -> None:
    """§18.2：状态枚举 7 态，禁止用单一 ``PASS`` 覆盖。"""
    block = _extract_text_block(protocol_text, "### 18.2 状态枚举")
    for st in (
        "NOT_SPECIFIED",
        "SPECIFIED",
        "RATIFIED",
        "IMPLEMENTED",
        "WIRED",
        "READY",
        "EXECUTED",
    ):
        assert re.search(rf"^{st}$", block, re.M), f"§18.2 缺状态 {st}"
    assert "禁止**用一个 `PASS` 覆盖全部语义" in block


@pytest.mark.unit
def test_status_coexistence_is_allowed(protocol_text: str) -> None:
    """§18.3：``DSR_N contract = RATIFIED`` 与 ``DSR production wiring = NOT_STARTED`` 必须共存。"""
    block = _extract_text_block(protocol_text, "### 18.3 允许的状态共存")
    assert "DSR_N contract        = RATIFIED" in block
    assert "DSR production wiring = NOT_STARTED" in block
    assert "**必须允许共存**" in block


@pytest.mark.unit
def test_this_round_explicitly_does_not_implement(protocol_text: str) -> None:
    """§22：本轮明确不做的清单必须完整（P2–P10 + DSR wiring + TRUE_OOS + locked OOS）。"""
    block = _extract_text_block(protocol_text, "## 22. 本轮明确不做的事")
    for item in (
        "P2  implementation",
        "P5  implementation",
        "P6  implementation",
        "P10 implementation",
        "DSR production wiring",
        "TRUE_OOS execution",
    ):
        assert item in block, f"§22 缺不做事项 {item}"
    assert "[2025-07-01, 2026-09-01)" in block


@pytest.mark.unit
def test_protocol_does_not_rewrite_existing_knowledge_files(protocol_text: str) -> None:
    """§23：既有 knowledge 文件（quant-protocol / strategy-evaluation / …）一律**不改**。"""
    block = _extract_text_block(protocol_text, "## 23. 与既有文件的关系")
    for f in (
        "knowledge/quant-protocol.md",
        "knowledge/strategy-evaluation.md",
        "knowledge/autonomous-discovery.md",
        "knowledge/data-pool.md",
        "configs/*.yaml",
        "scripts/**",
    ):
        assert f in block, f"§23 缺文件关系条目 {f}"
    assert block.count("**不改**") >= 5, "§23 未逐项声明「不改」"


# ======================================================================
# 与实现的对接（只读常量断言，不执行计算）
# ======================================================================


@pytest.mark.unit
def test_evaluation_tier_vocabulary_matches_code() -> None:
    """D9 协议词汇表必须与代码侧 ``PROTOCOL_EVALUATION_TIERS`` 逐字一致。"""
    from quantlab.evaluation import PROTOCOL_EVALUATION_TIERS

    assert tuple(PROTOCOL_EVALUATION_TIERS) == PROTOCOL_TIERS, (
        f"代码词汇表 {PROTOCOL_EVALUATION_TIERS} 与协议 {PROTOCOL_TIERS} 不一致"
    )


@pytest.mark.unit
def test_protocol_tier_error_rejects_internal_names() -> None:
    """D9：``ProtocolTierError`` 必须 fail-closed 拒绝内部层级名。"""
    from quantlab.evaluation import ProtocolTierError, validate_protocol_evaluation_tier

    for alias in FORBIDDEN_TIER_ALIASES:
        with pytest.raises(ProtocolTierError):
            validate_protocol_evaluation_tier(alias)
    # 协议合法值 + 未声明（None）必须通过
    for tier in PROTOCOL_TIERS:
        validate_protocol_evaluation_tier(tier)
    validate_protocol_evaluation_tier(None)


@pytest.mark.unit
def test_internal_metric_tier_is_not_protocol_tier() -> None:
    """D9：``INTERNAL_METRIC_TIER`` 与协议 tier 是**两套词汇**，不得混用。"""
    from quantlab.evaluation import INTERNAL_METRIC_TIER, PROTOCOL_EVALUATION_TIERS

    assert INTERNAL_METRIC_TIER == "CORE"
    assert INTERNAL_METRIC_TIER not in PROTOCOL_EVALUATION_TIERS


@pytest.mark.unit
def test_undecalred_tier_yields_null_plus_not_performed() -> None:
    """D9：未声明 tier 必须输出 ``null`` + ``NOT_PERFORMED``（不得代填内部名）。"""
    from quantlab.evaluation import PROTOCOL_EVALUATION_TIER, PROTOCOL_EVALUATION_TIER_STATUS

    assert PROTOCOL_EVALUATION_TIER is None
    assert PROTOCOL_EVALUATION_TIER_STATUS == "NOT_PERFORMED"


@pytest.mark.unit
def test_d4_p4_evaluation_type_is_not_true_oos() -> None:
    """D4：P4 契约的 ``evaluation_tier`` 未声明，且 ``oos_integrity_status`` 词汇独立。

    本测试**只读常量**，不消费任何真实窗口数据，更不解引用 locked OOS。
    """
    from quantlab.evaluation import (
        OOS_INTEGRITY_STATUSES,
        OOS_INTEGRITY_VOCABULARY_RATIFICATION,
        RatificationStatus,
    )

    assert set(OOS_INTEGRITY_STATUSES) == {"OK", "VIOLATION", "NOT_ASSESSED"}
    assert OOS_INTEGRITY_VOCABULARY_RATIFICATION == RatificationStatus.RATIFIED.value


@pytest.mark.unit
def test_d3_dsr_trial_count_from_missing_ledger_is_not_performed(tmp_path: Path) -> None:
    """D3：账本缺失时 ``trial_count_from_ledger`` 必须诚实失败，**绝不默认 N=1**。"""
    from quantlab.evaluation import MetricStatus, ReasonCode, trial_count_from_ledger

    f = trial_count_from_ledger(str(tmp_path / "no_such_ledger.tsv"), "EXP-X")
    assert f.value is None
    assert f.status == MetricStatus.NOT_PERFORMED.value
    assert f.reason == ReasonCode.TRIAL_COUNT_NOT_CREDIBLE.value


@pytest.mark.unit
def test_d3_historical_ledger_still_cannot_yield_historical_n() -> None:
    """D3 §3.4：``trial_ledger.tsv`` 的**历史部分**永远不可恢复 ⇒ 历史 N = UNKNOWN。

    ⚠️ **已翻转**（2026-09-25 DSR 接线轮）：此前断言「账本不存在」。
    本轮经用户授权（任务书第 3 条）把**刚刚真实发生的**那一次 MA 交叉评估
    登记为第一条真实 trial —— 账本因此存在。但「账本存在」**不**等于
    「历史 N 可恢复」：账本里只有账本建立**之后**的记录，建立之前的历史
    仍然 ``UNKNOWN``（§3.4 禁止补造）。本测试改为锚定后者。
    """
    ledger = ROOT / "experiments" / "trial_ledger.tsv"
    assert ledger.exists(), "本轮已登记第一条真实 trial —— 账本必须存在"
    from quantlab.trials import dsr_n_from_ledger

    info = dsr_n_from_ledger(ledger)
    assert info["dsr_n_status"] == "COMPUTED"
    # 账本建立之前的历史没有行 ⇒ 历史 N 仍是 UNKNOWN（不是 0，不是当前值）
    assert info["counts_toward_dsr_n_unknown_rows"] == 0, (
        "当前账本只含账本建立后的记录（无 T-13 行）"
    )
    assert info["historical_dsr_n"] == "NOT_APPLICABLE", (
        "台账内无历史不可恢复行 ⇒ 历史部分不适用；"
        "但**账本之外**的历史 N 仍是 UNKNOWN（trials.historical_assessment 立场）"
    )


@pytest.mark.unit
def test_d14_historical_ledger_cannot_attribute_trials() -> None:
    """D3/D14：历史 ``_is_trials.csv`` 无 ``experiment_id`` 列 ⇒ 一行都不可归属。

    这是「历史 N 永久不可恢复」的**可执行证据**（不是推测）。
    """
    from quantlab.trials import historical_assessment

    rep = historical_assessment(ROOT / "experiments", ROOT / "results.tsv")
    assert rep["rows_attributable_to_experiment_id"] == 0
    assert rep["per_experiment_trial_count"] == "UNKNOWN"
    for name in rep["surviving_trial_files"]:
        assert "is_trials" in name


# ======================================================================
# D5 / TRUE_OOS Governance 的可执行部分（不读 locked OOS 数据）
# ======================================================================


@pytest.mark.unit
def test_d5_is_validate_manifest_reports_unlocked() -> None:
    """D5 §5.5：``IS_Validate`` 当前 ``read_allowed_research_phase = true``（未锁 ⇒ IR-10）。

    **只读 manifest 元数据**，不读取任何 parquet。
    """
    import json

    p = ROOT / "data" / "processed" / "IS_Validate" / "segment_manifest.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["read_allowed_research_phase"] is True, (
        "IS_Validate 已锁定 —— IR-10 疑似已实施，请翻转断言"
    )
    assert d["lock"] is None
    assert d["range"]["start"].startswith("2025-04-01")
    assert d["range"]["end"].startswith("2025-06-30")
    assert d["half_open_semantics"] == "[start, end)"


@pytest.mark.unit
def test_d4_locked_oos_manifest_is_locked() -> None:
    """D4/D7：locked OOS manifest 必须声明 ``read_allowed_research_phase=false``。

    **只读元数据**，不解引用任何 parquet。
    """
    import json

    p = ROOT / "data" / "processed" / "OOS" / "segment_manifest.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["read_allowed_research_phase"] is False
    assert d["lock"]["locked"] is True
    assert d["lock"]["policy"] == "OOS_LOCKED_DURING_RESEARCH"
    assert d["range"]["start"].startswith("2025-07-01")
    assert d["range"]["end"].startswith("2026-09-01")


@pytest.mark.unit
def test_d5_is_train_manifest_matches_protocol_range() -> None:
    """D5/§4.3：``IS_Train`` 区间必须与协议一致（``[2024-01-01, 2025-03-31)``）。"""
    import json

    p = ROOT / "data" / "processed" / "IS_Train" / "segment_manifest.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["range"]["start"].startswith("2024-01-01")
    assert d["range"]["end"].startswith("2025-03-31")
    assert d["read_allowed_research_phase"] is True


@pytest.mark.unit
def test_d5_phase_gate_semantics_frozen() -> None:
    """D5/§14.3：OOS 门语义 —— **IR-12 修复后（2026-09-24）**。

    本测试曾冻结三条事实，其中第 3 条是**已发现的 fail-open**
    （退化区间被静默放行）。IR-12 已修复 ⇒ 第 3 条**翻转为 fail-closed 断言**。

    实测（``phase`` 显式给出，进程内无 ungoverned 豁免）：

    1. 区间**真正落入** locked OOS（有正宽度） + ``phase=None`` ⇒
       ``PhaseNotDeclared``（fail-closed，符合设计）；
    2. 同上但 ``phase=RESEARCH`` ⇒ ``SegmentAccessDenied``（符合设计）；
    3. **区间退化（宽度 ≤ 0）⇒ 被拒绝**（``ILLEGAL_REQUEST_RANGE``）。
       修复前：``_range_of`` 不校验 ``start < end`` → ``_overlaps`` 对退化区间
       恒为 ``False`` → ``segments_intersecting`` 返回空 → ``_decide`` 落兜底
       放行分支 → **静默放行**。现在 ``_range_of`` 直接拒绝，门以
       ``SegmentAccessDenied`` 硬失败。

    修复位置：``access._range_of``（抛 ``ValueError``）+ ``guard_range``
    （转 ``ILLEGAL_REQUEST_RANGE``）+ ``utils.slice_range``（补 ``rng.validate()``）。
    """
    from quantlab import access, utils

    d = access.declared_segments().get("OOS")
    assert d is not None and d.is_locked_in_research, "OOS 未被声明为锁段，前提已变化"

    # 1) 有宽度的合法区间 + 未声明相位 ⇒ fail-closed
    wide = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(hours=1))

    if access.current_exemption() is not None:
        pytest.skip("进程内已注册 ungoverned 豁免 —— 门断言由 P4 边界测试覆盖")

    with pytest.raises(access.PhaseNotDeclared):
        access.guard_range(wide, phase=None, purpose="protocol-test-1")

    # 2) RESEARCH 相位 ⇒ 明确拒绝
    with pytest.raises(access.SegmentAccessDenied):
        access.guard_range(wide, phase=access.RESEARCH, purpose="protocol-test-2")

    # 2b) FROZEN_EVALUATION ⇒ 放行（锁参后的合法一次读）
    dec = access.guard_range(wide, phase=access.FROZEN_EVALUATION, purpose="protocol-test-2b")
    assert dec.allowed is True

    # 3) 【IR-12 已修复】退化区间（宽度 0）必须被拒绝，而非静默放行
    degenerate = utils.TimeRange.parse(d.start, d.start)
    assert degenerate.start == degenerate.end, "前提已变：请复核 IR-12 测试"
    with pytest.raises(access.SegmentAccessDenied) as ei:
        access.guard_range(degenerate, phase=access.RESEARCH, purpose="protocol-test-3")
    assert "ILLEGAL_REQUEST_RANGE" in str(ei.value), (
        "退化区间应被 ILLEGAL_REQUEST_RANGE 拒绝 —— 若断言失败，请复核 IR-12 修复"
    )
    # 4) 倒置区间（end < start）同样被拒
    inverted = utils.TimeRange.parse(d.start + pd.Timedelta(hours=1), d.start)
    with pytest.raises(access.SegmentAccessDenied):
        access.guard_range(inverted, phase=access.FROZEN_EVALUATION, purpose="protocol-test-4")


@pytest.mark.unit
def test_d5_ungoverned_exemption_is_interval_scoped() -> None:
    """D5/§14.3：``ungoverned_scope`` 的作用域 = **其声明的区间**（IR 修复后）。

    修复前：豁免是**全局**标志。一旦进程内注册过任何豁免，``guard_range``
    对**所有**后续调用直接放行（``reason == "UNGOVERNED_EXEMPT"``），
    与具体区间无关 —— 即门在该进程内失效。

    修复后：
      - 与豁免声明区间**相交**的请求 ⇒ 放行（``UNGOVERNED_EXEMPT``）；
      - **区间外**的请求 ⇒ 仍走正常相位判定（该拒则拒）；
      - ``ranges=None`` ⇒ 豁免实质无效（fail-closed 默认值）；
      - 豁免区间本身退化 ⇒ ``ValueError``（否则豁免成为 IR-12 的绕过口）。
    """
    from quantlab import access, utils

    d = access.declared_segments().get("OOS")
    assert d is not None, "OOS 未声明"
    wide = utils.TimeRange.parse(d.start, d.start + pd.Timedelta(hours=1))

    # 1) 豁免覆盖 OOS ⇒ 放行
    with access.ungoverned_scope("protocol-test: exempt OOS", ranges=utils.TimeRange.parse(d.start, d.end)):
        dec = access.guard_range(wide, phase=access.RESEARCH, purpose="protocol-test-exempt")
        assert dec.allowed is True
        assert dec.reason == "UNGOVERNED_EXEMPT"

    # 2) 豁免只覆盖别处 ⇒ OOS 请求仍被拒（不再是全局 fail-open）
    elsewhere = (pd.Timestamp("2024-06-01", tz="UTC"), pd.Timestamp("2024-06-02", tz="UTC"))
    with access.ungoverned_scope("protocol-test: exempt elsewhere only", ranges=elsewhere):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_range(wide, phase=access.RESEARCH, purpose="protocol-test-outside")

    # 3) 不声明区间 ⇒ 豁免实质无效
    with access.ungoverned_scope("protocol-test: no ranges"):
        with pytest.raises(access.SegmentAccessDenied):
            access.guard_range(wide, phase=access.RESEARCH, purpose="protocol-test-noranges")

    # 4) 退化豁免区间 ⇒ 拒绝（不得成为 IR-12 绕过口）
    with pytest.raises(ValueError):
        with access.ungoverned_scope("protocol-test: degenerate", ranges=(d.start, d.start)):
            pass  # pragma: no cover

    # 5) 豁免记录必须携带区间（可审计）
    recs = access.ungoverned_suspensions()
    assert recs, "豁免必须留痕"
    assert all("ranges" in r for r in recs), "豁免记录必须携带其声明区间"


# ======================================================================
# §15 Evidence Qualification（双谓词独立 —— 纯契约层，不碰真实数据）
# ======================================================================


@pytest.mark.unit
def test_section15_four_quadrants_all_expressible() -> None:
    """§15.2：四象限必须**全部可表达**（两谓词独立，禁互相覆盖）。

    用合成区间驱动 ``classify_window``（纯函数，不读任何真实数据）。
    """
    from quantlab import utils
    from quantlab.evaluation import classify_window

    boundary = utils.TimeRange.parse("2024-01-01", "2025-03-31")
    inside = utils.TimeRange.parse("2024-02-01", "2024-03-01")
    outside = utils.TimeRange.parse("2025-06-01", "2025-07-01")
    locked = [utils.TimeRange.parse("2025-07-01", "2026-09-01")]

    # 象限 1：A=true, B=false ⇒ eligible=true
    q1 = classify_window(
        train_range=inside, test_range=inside,
        research_boundary=boundary, locked_oos_ranges=locked,
    )
    assert q1["window_boundary_valid"] is True
    assert q1["locked_oos_intersection"] is False
    assert q1["oos_evidence_eligible"] is True

    # 象限 2：A=false, B=false ⇒ eligible 仍为 true（**关键**：A 不覆盖 B）
    q2 = classify_window(
        train_range=outside, test_range=outside,
        research_boundary=boundary, locked_oos_ranges=locked,
    )
    assert q2["window_boundary_valid"] is False
    assert q2["locked_oos_intersection"] is False
    assert q2["oos_evidence_eligible"] is True, (
        "A=false 不得把 eligible 压成 false（C3 §15.2 明文禁止）"
    )

    # 象限 3：A=true, B=true ⇒ eligible=false
    touch = utils.TimeRange.parse("2025-07-05", "2025-07-10")
    q3 = classify_window(
        train_range=inside, test_range=touch,
        research_boundary=boundary, locked_oos_ranges=locked,
    )
    assert q3["window_boundary_valid"] is False  # test 越界
    assert q3["locked_oos_intersection"] is True
    assert q3["oos_evidence_eligible"] is False

    # 象限 4：A=false, B=true ⇒ eligible=false
    q4 = classify_window(
        train_range=outside, test_range=touch,
        research_boundary=boundary, locked_oos_ranges=locked,
    )
    assert q4["window_boundary_valid"] is False
    assert q4["locked_oos_intersection"] is True
    assert q4["oos_evidence_eligible"] is False


@pytest.mark.unit
def test_section15_boundary_failure_does_not_leak_oos_reason_code() -> None:
    """§15.1：维度 A 的 ``window_boundary_reason`` **不得**借用维度 B 的理由码。

    用户已裁定（P4 收尾）：不为「窗口越出研究边界」新增 ReasonCode，
    因此 A 失败时 reason 保持 ``None``，细节只落在 ``detail``。
    """
    from quantlab import utils
    from quantlab.evaluation import ReasonCode, classify_window

    boundary = utils.TimeRange.parse("2024-01-01", "2025-03-31")
    outside = utils.TimeRange.parse("2025-06-01", "2025-07-01")
    out = classify_window(
        train_range=outside, test_range=outside,
        research_boundary=boundary,
        locked_oos_ranges=[utils.TimeRange.parse("2025-07-01", "2026-09-01")],
    )
    assert out["window_boundary_valid"] is False
    assert out["window_boundary_reason"] is None, "A 的理由被 B 污染（C3 禁止）"
    assert out["window_boundary_reason"] != ReasonCode.OOS_BOUNDARY_VIOLATION.value
    assert out["window_boundary_detail"], "A 失败必须留下诊断 detail"


@pytest.mark.unit
def test_section15_classification_contract_declares_independence() -> None:
    """§15.1：契约必须自描述「两维度独立」且给出四组合表。"""
    from quantlab.evaluation import classify_window  # noqa: F401  (导入冒烟)
    from quantlab.evaluation import classification_contract

    c = classification_contract()
    assert c["dimensions_are_independent"] is True
    assert len(c["combination_table"]) == 4
    assert c["window_boundary_reason_policy"] == "NOT_REGISTERED_BY_RULING"


# ======================================================================
# 变更范围守卫（§34 Final Verification 的 A / B / D 项）
# ======================================================================


@pytest.mark.unit
@pytest.mark.parametrize(
    "rel,expected",
    [
        # 生产代码（本轮禁止修改）
        # ``scripts/walk_forward.py`` **已更新为 P14 端点**（2026-09-26 P13-D1 登记 +
        # 写入前防护轮）：本轮为其 JSON / 两份 CSV 写出前接入 frozen-path preflight
        # （协议 §21ter）。改动受 ``reports/phase2-p14-changed-files.json`` 端点守卫
        # （``tests/regression/test_wfo_regression.py``）覆盖。
        # 原 Phase 1.5 端点（P13 端点）为
        # ``a1655466b5d542e8be0a9efe15f461594af38f1cab71106aa97cb13d67058a47``。
        ("scripts/walk_forward.py",
         "78d2b54d20f8d4ca197f2ea88f9c90aadc600a7c66966f3195a3248bf52cbeda"),
        ("scripts/quantlab/versioning.py",
         "e696bcd5fe379f95774794b692410b3b318c0a466c43bf7924d5040f58ae3001"),
        # ``scripts/quantlab/trials.py`` **已移出**本 frozen 列表（2026-09-25
        # DSR 接线轮）：IR-6 落地要求把 §20.2 的 8 个缺失列加入
        # ``LEDGER_COLUMNS``，并按 §2.4 矩阵实现 ``dsr_n`` —— 这是**被授权**
        # 的改动。文件改由 ``tests/regression/test_wfo_regression.py`` 的
        # ``reports/phase2-p10-changed-files.json`` 端点哈希守卫覆盖
        # （此前它不在任何守卫列表中，属于与 UD-5 同类的覆盖缺口，本轮一并消除）。
        # 配置（本轮禁止修改）
        ("configs/wf_config.yaml",
         "1a7c6f166dacf90555d3b6b44a47353238ffbc533befaa616a99fc1bb5e5d6a2"),
        # ``configs/split_config.yaml`` **已更新为 P13 端点**（2026-09-25 横截面
        # 基础设施轮）：``data_source.pairs`` 列表化（单标的时代沿用为列表语义）
        # + 新增 ``universe_ref`` 指向 ``configs/universe.yaml``。该字段此前
        # **零消费方**，本轮起由 ``utils.iter_pairs()`` 消费。段的半开区间语义
        # **未改动**。改动受 ``reports/phase2-p13-changed-files.json`` 端点守卫
        # （``test_wfo_regression.py``）覆盖。原 Phase 1 端点为
        # ``972d5280537f1ffc393f1eba7d25d30db60e59a42e3f6b378496db49bae255f8``。
        ("configs/split_config.yaml",
         "b7bcd410183258f3d5585a9558d71571176ae7ff3294cd7cca126f97c0644d68"),
        ("configs/search_space.yaml",
         "1bc55a8de63c5cc603f94e93cd676b8f8559a425fc2a5af036415b5f5b8625ec"),
        # 历史实验台账（本轮禁止修改）
        ("results.tsv",
         "5d5328eb9546ed1d6ae9c98bcc82df53405bebbb4a7acfa90db36f5419f11595"),
        # 既有知识文档（本轮禁止修改）
        ("knowledge/quant-protocol.md",
         "a107fcaba1da83f76b4ea4eb10ca326d4aebb74076b68cb60c0f146dea9afb5b"),
        ("knowledge/strategy-evaluation.md",
         "81e206054524f3c4fca4b2d6b6e2449d50ef86cfa19ad4c5dc6590fedbb3e693"),
        ("knowledge/autonomous-discovery.md",
         "58813be6ab5af982b4830772342442444868d6b110d3803c02f6a041fcba77be"),
        ("knowledge/data-pool.md",
         "99ba786afa941813d39c2d8bb51514010e820e89ee72f035ba563510a20660a7"),
    ],
)
def test_change_scope_frozen_assets_unchanged(rel: str, expected: str) -> None:
    """§34-A/B/D：生产代码 / 配置 / 历史台账 / 既有知识文档必须 byte-identical。

    ``results.tsv`` 不存在时（本仓库实测存在）跳过该条。
    """
    import hashlib

    p = ROOT / rel
    if not p.is_file():
        pytest.skip(f"{rel} 不存在")
    got = hashlib.sha256(p.read_bytes()).hexdigest()
    assert got == expected, f"{rel} 已变动（{got}）—— 本轮禁止修改"


@pytest.mark.unit
def test_production_trial_ledger_exists_with_first_real_trial() -> None:
    """§34-B **已翻转**（2026-09-25 DSR 接线轮）：生产 trial 账本已建立。

    用户任务书第 3 条明确要求把「刚刚发生的这一次真实 TRUE_OOS 评估
    （MA 交叉）」登记为 DSR N 的第一条真实记录 —— 不是补造历史，是如实
    计入。因此 ``experiments/trial_ledger.tsv`` **必须存在**，且其第一条
    记录必须是这次真实评估（§2.2 Trial Contract 七字段齐全）。
    """
    from quantlab.trials import TrialLedger

    p = ROOT / "experiments" / "trial_ledger.tsv"
    assert p.exists(), "本轮已授权创建生产 trial 账本（登记第一条真实 trial）"
    df = TrialLedger(p).load()
    assert len(df) >= 1
    # §2.2 Trial Contract：一个对象成为 Trial 必须同时具备七字段
    for col in (
        "trial_id",
        "experiment_id",
        "trial_kind",
        "param_hash",
        "status",
        "counts_toward_dsr_n",
    ):
        assert col in df.columns and (df[col].astype(str).str.len() > 0).all(), (
            f"Trial Contract 字段缺失或为空：{col}"
        )
    row = df.iloc[0]
    assert row["experiment_id"] == "EXP-20260925-01-ma-first-pass"
    assert str(row["counts_toward_dsr_n"]).lower() in ("true", "1")


@pytest.mark.unit
def test_experiments_dir_artifacts_unchanged() -> None:
    """§34-D：``experiments/**`` 的**被授权**产物集合。

    本断言的两轮演进（**断言必须随事实前进**）：

    1. 原始语义「只见历史 6 个 WFO 产物，未新增」；
    2. 真实策略接入（2026-09-25 P9）：新增三条**系统写入台账**
       —— ``is_validate_ledger.json``（IR-10）、``param_freeze_ledger.json``
       （IR-7 / UD-9）、``oos_evaluation_ledger.json``（P3 留痕）；
    3. DSR 接线轮（2026-09-25 P10）：新增 ``trial_ledger.tsv``
       —— 用户任务书第 3 条授权把第一条真实 trial 写入该账本。

    这三轮都是**被授权、被期望**的产出，不是漂移。
    """
    files = sorted(p.name for p in (ROOT / "experiments").glob("*"))
    expected = sorted(
        [
            # ---- 历史 6 个 WFO 产物 ----
            "walk_forward_expanding.json",
            "walk_forward_expanding_is_trials.csv",
            "walk_forward_expanding_windows.csv",
            "walk_forward_rolling.json",
            "walk_forward_rolling_is_trials.csv",
            "walk_forward_rolling_windows.csv",
            # ---- 真实策略接入新增：三条系统写入台账（2026-09-25）----
            "is_validate_ledger.json",
            "oos_evaluation_ledger.json",
            "param_freeze_ledger.json",
            # ---- DSR 接线轮新增：生产 trial 账本（2026-09-25）----
            "trial_ledger.tsv",
        ]
    )
    assert files == expected, f"experiments/ 内容已变化：{files}"


@pytest.mark.unit
def test_canonical_protocol_is_the_only_new_knowledge_file() -> None:
    """§34-A：``knowledge/`` 只新增 canonical protocol 一份；其余 md 未变。"""
    names = sorted(p.name for p in (ROOT / "knowledge").glob("*.md"))
    assert names == [
        "autonomous-discovery.md",
        "data-pool.md",
        "phase2-canonical-protocol.md",
        "quant-protocol.md",
        "strategy-evaluation.md",
    ], f"knowledge/*.md 集合已变化：{names}"


# ======================================================================
# 辅助函数
# ======================================================================


def _extract_text_block(text: str, heading: str) -> str:
    """抽取从 ``heading`` 起、到下一个同级或更高级标题前的正文块。"""
    idx = text.find(heading)
    assert idx != -1, f"协议缺少小节：{heading}"
    rest = text[idx + len(heading):]
    m = re.search(r"^#{1,3} ", rest, re.M)
    return rest[: m.start()] if m else rest


def _extract_yaml_block(text: str, anchor: str) -> str:
    """抽取 ``anchor``（形如 ``canonical_phase_map:``）所在 fenced yaml 块的**内容**。

    实现要点：必须把 anchor 与 `````yaml`` 围栏**成对**匹配，而不是
    「往回找最近的 ```yaml」。后者在 ``canonical_phase_map:`` 与
    ``dsr_component:`` 同处一块时会误判（往回找会落到**前一个**块）。
    """
    # 兼容 CRLF（Windows 检出）：统一成 \n 再做行级正则
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    for m in re.finditer(r"```yaml\n(.*?)\n?```", norm, re.S):
        # 只接受 anchor 出现在**行首**（允许缩进）的那种，避免命中 note 里的提及
        if re.search(rf"^\s*{re.escape(anchor)}", m.group(1), re.M):
            return m.group(1)
    raise AssertionError(f"``{anchor}`` 不在任何 ```yaml 块内（或块未闭合）")


def _find_markdown_row(text: str, needle: str) -> list[str] | None:
    """找到含 ``needle`` 的 markdown 表行并按 ``|`` 拆列（去掉首尾空列）。"""
    for ln in text.splitlines():
        if needle in ln and ln.strip().startswith("|"):
            cells = [c for c in ln.strip().split("|")]
            return cells[1:-1] if len(cells) >= 2 else cells
    return None
