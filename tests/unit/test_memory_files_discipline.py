"""记忆文件分工与体量守卫（协议 §21octies）。

设计纪律（与 ``test_phase2_canonical_protocol.py`` 一致）
-------------------------------------------------------
1. **纯只读**：只读 ``.workbuddy/memory/*`` 与 ``scripts/quantlab/trim_memory.py``。
2. **不依赖运行环境**：不联网、不执行实验入口。
3. **反例方向写清楚**：本套件守住的是「**规则/指针**在 ``MEMORY.md``、
   **数值/登记**在 ``REGISTERS.md``」这一分工。若未来有人把数值写回 ``MEMORY.md``
   或把体量顶到上限边缘，测试会**失败并指出原因** —— 这是**有意**的。

为什么这些断言必要
------------------
``MEMORY.md`` 有**注入上限**（默认 10000 **字节**）。此前维护方式是人眼反复
「删几行 → 量长度 → 还超 → 再删」：既慢，又把「字符数」当「字节数」
（1 个中文 = 3 字节），必然低估。本套件把「字节上限 + 目标余量 + 分工」
变成**机器可验证**的契约。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MEMORY_MD = ROOT / ".workbuddy" / "memory" / "MEMORY.md"
REGISTERS_MD = ROOT / ".workbuddy" / "memory" / "REGISTERS.md"
TRIM_SCRIPT = ROOT / "scripts" / "quantlab" / "trim_memory.py"
PROTOCOL_MD = ROOT / "knowledge" / "phase2-canonical-protocol.md"

#: 与 ``trim_memory.py`` 保持一致的常量（此处**独立**声明，避免 import 耦合）。
INJECTION_LIMIT_BYTES = 10_000
TARGET_RATIO = 0.75


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _nbytes(text: str) -> int:
    return len(text.encode("utf-8"))


# ======================================================================
# 1. 体量：必须按**字节**守在目标线内
# ======================================================================


def test_memory_md_exists() -> None:
    assert MEMORY_MD.is_file(), f"缺少 {MEMORY_MD}"


def test_memory_md_is_within_target_bytes() -> None:
    """``MEMORY.md`` 必须 ≤ 上限 × 目标比例（**字节**）。"""
    n = _nbytes(_read(MEMORY_MD))
    target = int(INJECTION_LIMIT_BYTES * TARGET_RATIO)
    assert n <= target, (
        f"MEMORY.md = {n} 字节 > 目标 {target} 字节"
        f"（{TARGET_RATIO:.0%} × {INJECTION_LIMIT_BYTES}）。"
        f"请运行 scripts/quantlab/trim_memory.py --plan 查看下沉计划。"
    )


def test_memory_md_is_within_hard_limit_bytes() -> None:
    """硬上限（= 注入上限），与目标线**分开**断言，给出更清楚的失败信息。"""
    n = _nbytes(_read(MEMORY_MD))
    assert n <= INJECTION_LIMIT_BYTES, (
        f"MEMORY.md = {n} 字节 > 注入上限 {INJECTION_LIMIT_BYTES} 字节。"
    )


def test_memory_md_uses_lf_only() -> None:
    """必须是 LF（Windows 的 ``write_text`` 会把 ``\\n`` 翻成 ``\\r\\n`` —— P15-D2a 教训）。"""
    raw = MEMORY_MD.read_bytes()
    assert b"\r\n" not in raw, "MEMORY.md 含 CRLF —— 写盘应显式 newline='\\n'"


def test_registers_md_uses_lf_only() -> None:
    raw = REGISTERS_MD.read_bytes()
    assert b"\r\n" not in raw, "REGISTERS.md 含 CRLF"


# ======================================================================
# 2. 分工：规则在 MEMORY，数值在 REGISTERS
# ======================================================================


def test_memory_md_declares_its_responsibility() -> None:
    """``MEMORY.md`` 必须**显式声明**自己只放规则/指针（否则分工不可审计）。"""
    text = _read(MEMORY_MD)
    assert "职责定义" in text, "MEMORY.md 必须含「职责定义」节"
    for token in ("规则", "指针", "REGISTERS.md"):
        assert token in text, f"MEMORY.md 职责定义必须提到 {token!r}"


def test_memory_md_points_to_registers_and_logs() -> None:
    """指针齐备：必须指向登记册与日志。"""
    text = _read(MEMORY_MD)
    assert "REGISTERS.md" in text
    assert "<date>.md" in text or "date>.md" in text


#: 这些是**轮次数值**，属于登记册；**不得**出现在 ``MEMORY.md``。
_NUMERIC_SMOKE_MARKERS: tuple[str, ...] = (
    "1099p",  # 测试基线（passed 数）
    "P15=1099",
    "dsr_n",
    "cost_rate",
    "0.0963",
    "93.4%",
    "2.133",
)


@pytest.mark.parametrize("marker", _NUMERIC_SMOKE_MARKERS)
def test_memory_md_contains_no_round_specific_numbers(marker: str) -> None:
    """数值型「轮次记录」不应停留在 ``MEMORY.md``（应已下沉到 ``REGISTERS.md``）。"""
    text = _read(MEMORY_MD)
    assert marker not in text, (
        f"MEMORY.md 出现了轮次数值 {marker!r} —— 应下沉到 REGISTERS.md"
    )


def test_registers_md_carries_the_migrated_numbers() -> None:
    """反向断言：下沉目标必须**真的**承接了这些数值（防止“下沉”变成“删除”）。"""
    text = _read(REGISTERS_MD)
    for marker in ("1099p", "dsr_n", "0.0963"):
        assert marker in text, f"REGISTERS.md 未承接迁移数值 {marker!r}"


def test_registers_md_declares_sunk_rules() -> None:
    """下沉的**规则**也必须在登记册里可追溯（不是只在 MEMORY 少了一段）。"""
    text = _read(REGISTERS_MD)
    assert "下沉的规则" in text, "REGISTERS.md 必须含「从 MEMORY.md 下沉的规则」节"
    for token in ("架构铁律", "环境与口径", "契约与约定", "哈希守卫链"):
        assert token in text, f"REGISTERS.md 下沉节缺少 {token!r}"


# ======================================================================
# 3. 工具与协议：契约必须成对
# ======================================================================


def test_trim_script_exists_and_declares_byte_target() -> None:
    src = _read(TRIM_SCRIPT)
    assert "INJECTION_LIMIT_BYTES" in src
    assert "TARGET_RATIO" in src
    assert "encode(\"utf-8\")" in src, "必须按字节计算（encode utf-8）"


def test_trim_script_never_silently_truncates() -> None:
    """脚本**不得**静默截断：必须存在「需要人工决定」的停机分支。"""
    src = _read(TRIM_SCRIPT)
    assert "need_human" in src, "必须保留 need_human 停机判定"
    assert "PROTECTED_PRIORITY" in src, "必须保护高优先级节"


def test_trim_script_target_ratio_matches_test_constant() -> None:
    """测试常量与脚本常量必须一致（防止两边各写一个数）。"""
    src = _read(TRIM_SCRIPT)
    m = re.search(r"^TARGET_RATIO\s*=\s*([0-9.]+)", src, flags=re.MULTILINE)
    assert m, "未找到 TARGET_RATIO 定义"
    assert float(m.group(1)) == pytest.approx(TARGET_RATIO), (
        f"脚本 TARGET_RATIO={m.group(1)} != 测试 {TARGET_RATIO}"
    )


def test_protocol_declares_memory_file_division() -> None:
    """协议必须含 §21octies（记忆文件分工），否则分工无权威来源。"""
    text = _read(PROTOCOL_MD)
    assert "21octies" in text, "协议缺少 §21octies"
    assert "记忆文件分工" in text
    assert "trim_memory.py" in text
