"""DSR 单位一致性测试（DSR-DESIGN §4；授权 §5）。

- 频率不变性：``DSR(annualized, AF) ≡ DSR(per_bar)`` **精确相等**；
- 年化必须显式声明 AF（fail-closed，禁止默认）；
- 换算律：``SR_bar = SR_ann/√AF``；``SE(SR_ann) = √AF·SE(SR_bar)``；
- 陷阱演示：把年化 SR 直接代入 Mertens 公式 ≠ 正确结果（公式含一次项，
  非齐次）——单位混用的数学根源，固化为回归测试。
"""

from __future__ import annotations

import math

import pytest

from quantlab.evaluation import (
    DSRInput,
    make_field,
    deflated_sharpe_ratio,
    sharpe_standard_error,
)

pytestmark = pytest.mark.unit

AF = 8760.0  # 1h


def _inp(sr, freq="per_bar", af=None, n=1000, t=2000, **over):
    base = dict(
        observed_sharpe=make_field(sr, "x", frequency=freq),
        trial_count=make_field(n, "l"),
        sample_size=make_field(t, "x"),
        skewness=make_field(-0.1, "x", estimator="population"),
        kurtosis=make_field(4.0, "x", estimator="population"),
        return_frequency=make_field("1h", "c"),
    )
    if af is not None:
        base["annualization_factor"] = make_field(af, "resolve_annualization")
    base.update(over)
    return DSRInput(**base)


def test_frequency_invariance_is_exact():
    sr_ann = 1.5
    r_ann = deflated_sharpe_ratio(_inp(sr_ann, freq="annualized", af=AF))
    r_bar = deflated_sharpe_ratio(_inp(sr_ann / math.sqrt(AF), freq="per_bar"))
    assert r_ann["value"] == r_bar["value"]  # 精确（同一内部路径），非 approx
    assert r_ann["intermediate"]["sr_per_bar"] == pytest.approx(r_bar["intermediate"]["sr_per_bar"])


@pytest.mark.parametrize("sr_ann", [0.0, 0.5, 1.0, 3.0, 10.0])
def test_frequency_invariance_holds_across_magnitudes(sr_ann):
    r_ann = deflated_sharpe_ratio(_inp(sr_ann, freq="annualized", af=AF))
    r_bar = deflated_sharpe_ratio(_inp(sr_ann / math.sqrt(AF), freq="per_bar"))
    assert r_ann["value"] == r_bar["value"]


def test_conversion_echo_reports_per_bar_value_and_rule():
    r = deflated_sharpe_ratio(_inp(1.5, freq="annualized", af=AF))
    conv = r["inputs"]["conversions"]
    assert conv["observed_sharpe_per_bar"] == pytest.approx(1.5 / math.sqrt(AF))
    assert conv["observed_sharpe_frequency"] == "annualized"
    assert conv["annualization_factor"] == AF
    assert "SR_bar = SR_ann / √AF" in conv["rule"]


def test_se_annualized_scaling_law_reported():
    r = deflated_sharpe_ratio(_inp(1.5, freq="annualized", af=AF))
    inter = r["intermediate"]
    assert inter["se_sharpe_annualized"] == pytest.approx(
        math.sqrt(AF) * inter["se_sharpe_per_bar"], rel=1e-15)


def test_missing_af_for_annualized_is_rejected_fail_closed():
    r = deflated_sharpe_ratio(_inp(1.5, freq="annualized", af=None))
    assert r["value"] is None and r["status"] == "FAILED"
    assert r["annualization_mismatch"] is True


def test_per_bar_does_not_need_af():
    r = deflated_sharpe_ratio(_inp(0.1, freq="per_bar", af=None))
    assert r["status"] == "COMPLETED"
    assert r["inputs"]["conversions"]["annualization_factor"] is None


def test_external_emr_annualized_converted_to_per_bar():
    emr_ann = 2.0
    r = deflated_sharpe_ratio(_inp(
        0.5, freq="annualized", af=AF,
        expected_max_sharpe=make_field(emr_ann, "ext", frequency="annualized")))
    assert r["intermediate"]["expected_max_sharpe_per_bar"] == pytest.approx(
        emr_ann / math.sqrt(AF))


def test_trap_demo_naive_annualized_plug_into_mertens_differs():
    """单位陷阱的数学根源：Mertens 公式含一次项 −γ3·SR，非齐次 ⇒
    把年化 SR 直代入得到的 σ_ann ≠ √AF·σ_bar（γ3≠0 时）。

    本实现通过「先归一到逐 bar」结构性规避 —— 本测试钉住该差异的存在，
    防止未来有人「简化」掉换算。
    """
    sr_bar, g3, g4, t = 0.08, -0.5, 5.0, 2000
    af = 8760.0
    sr_ann = sr_bar * math.sqrt(af)
    correct = sharpe_standard_error(sr_bar, g3, g4, t)          # 逐 bar 口径（本实现路径）
    naive_ann = sharpe_standard_error(sr_ann, g3, g4, t)        # 陷阱：年化直代
    scaled = math.sqrt(af) * correct                            # 正确的年化缩放
    assert naive_ann != pytest.approx(scaled, rel=1e-6)         # 两者显著不同
    # 差异是巨大的（本例 >10 倍）—— 直代年化会彻底扭曲不确定性度量
    assert abs(naive_ann - scaled) / scaled > 0.10


def test_return_frequency_is_informational_only():
    r1 = deflated_sharpe_ratio(_inp(0.1, return_frequency=make_field("1h", "c")))
    r2 = deflated_sharpe_ratio(_inp(0.1, return_frequency=make_field("4h", "c")))
    assert r1["value"] == r2["value"]
    assert r1["inputs"]["return_frequency"]["value"] == "1h"
    assert r2["inputs"]["return_frequency"]["value"] == "4h"
