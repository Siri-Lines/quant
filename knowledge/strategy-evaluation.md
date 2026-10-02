# Strategy Evaluation Protocol

**Status:** Mandatory
**Type:** Evaluation Specification / Evaluation Contract
**Scope:** All strategy evaluation, backtesting, robustness testing, statistical validation, and final research reporting
**Parent Protocol:** `knowledge/quant-protocol.md`

---

# 1. Purpose

This document defines the mandatory evaluation protocol for quantitative trading strategies.

The objective is not to identify the strategy with the most attractive historical backtest.

The objective is to determine whether a strategy provides:

1. credible historical evidence;
2. acceptable risk-adjusted performance;
3. meaningful out-of-sample evidence;
4. robustness across parameters and market conditions;
5. statistical evidence that is not obviously explained by multiple testing or selection bias;
6. realistic execution assumptions;
7. reproducible research results.

A strategy must not be considered validated because of a single strong metric.

The evaluation system must distinguish:

* Historical Observation
* Statistical Evidence
* Interpretation
* Hypothesis
* Limitation

Historical backtest results must never be presented as certainty about future profitability.

---

# 2. Evaluation Philosophy

The following principles are mandatory.

### 2.1 Performance

> High Return ≠ High Risk-Adjusted Return

A high absolute return does not by itself establish strategy quality.

---

### 2.2 Sharpe

> High Sharpe ≠ Statistically Significant Sharpe

A high Sharpe Ratio may result from:

* short sample length;
* favorable regime;
* parameter optimization;
* multiple testing;
* non-normal return distributions;
* selection bias.

Therefore Sharpe must be evaluated together with statistical and robustness evidence.

---

### 2.3 Out-of-Sample

> Strong IS ≠ Strong OOS

In-sample performance is not sufficient evidence of generalization.

OOS results must remain isolated from strategy development and parameter selection.

---

### 2.4 Robustness

> Good OOS ≠ Robust Strategy

A strategy may perform well in one OOS period while remaining highly sensitive to:

* parameters;
* market regime;
* execution assumptions;
* transaction costs;
* liquidity;
* individual trades;
* individual assets;
* specific historical events.

---

### 2.5 Future Performance

> Robust Strategy ≠ Guaranteed Future Profit

Historical evidence can support or weaken a hypothesis.

It cannot guarantee future returns.

---

# 3. Evaluation Pipeline

The standard evaluation pipeline is:

```text
Backtest
    ↓
Performance Metrics
    ↓
Risk Metrics
    ↓
IS / Validation / OOS Evaluation
    ↓
Monte Carlo
    ↓
Parameter Stability
    ↓
Walk-Forward Analysis
    ↓
WFE Analysis
    ↓
Regime Analysis
    ↓
Stress Testing
    ↓
Transaction Cost / Execution Sensitivity
    ↓
Multiple Testing Analysis
    ↓
DSR
    ↓
Concentration Analysis
    ↓
Failure Mode Analysis
    ↓
Reproducibility Check
    ↓
Final Evidence Assessment
    ↓
Final Research Report
```

Major evaluation components must not be silently omitted.

If a component is not performed, the evaluation output must explicitly record the reason.

---

# 4. Evaluation Tier

Every strategy evaluation must declare an `evaluation_tier` before evaluation begins.

Supported tiers:

## 4.1 EXPLORATORY

Used for early-stage hypothesis testing and research exploration.

Minimum requirements:

* Basic Performance Metrics
* Basic Risk Metrics
* IS / Validation / OOS separation
* Trade Count
* Transaction Costs
* Basic Failure Analysis

The following may be omitted during exploratory research:

* Monte Carlo
* Parameter Stability
* Walk-Forward Analysis
* DSR
* Regime Analysis
* Stress Testing

However, every omitted evaluation must be explicitly marked with an evaluation status and reason.

---

## 4.2 MAJOR_CANDIDATE

Used when a strategy has demonstrated sufficient preliminary evidence to justify deeper robustness testing.

Required:

* All EXPLORATORY requirements
* Monte Carlo
* Parameter Stability
* Walk-Forward Analysis
* WFE where applicable
* Trial Count
* Multiple Testing Analysis
* DSR
* Cost / Execution Sensitivity
* Failure Mode Analysis
* Reproducibility Check

Regime Analysis and Stress Testing should normally be performed unless demonstrably not applicable.

---

## 4.3 FINAL_CANDIDATE

Used for a strategy that is being considered for final research conclusions or deployment consideration.

Required:

* All MAJOR_CANDIDATE requirements
* Full IS / Validation / OOS comparison
* Monte Carlo with documented methodology and reproducibility parameters
* Parameter Stability
* Walk-Forward Analysis
* WFE analysis where applicable
* Regime Analysis
* Stress Testing
* Concentration Analysis
* Equity Curve / Rolling Metrics Analysis
* Multiple Testing Analysis
* DSR
* Reproducibility Check
* Complete Failure Mode Analysis
* Complete Evidence Assessment

A FINAL_CANDIDATE evaluation must not silently omit a required evaluation.

If a required evaluation cannot be performed because of insufficient data or infrastructure limitations, it must be marked explicitly as:

`INSUFFICIENT_DATA`

or:

`NOT_PERFORMED`

with a documented reason.

---

# 5. Evaluation Status

Every major evaluation component must have exactly one explicit status.

Allowed statuses:

| Status              | Meaning                                                                                                                                                                     |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `COMPLETED`         | Evaluation was performed successfully and produced valid results.                                                                                                           |
| `WARNING`           | Evaluation was performed but produced a material warning or instability that must be reported.                                                                              |
| `NOT_PERFORMED`     | Evaluation was not executed. A reason is mandatory.                                                                                                                         |
| `NOT_APPLICABLE`    | The evaluation does not logically apply to the strategy. A reason is mandatory.                                                                                             |
| `INSUFFICIENT_DATA` | The evaluation could not be performed because required data was insufficient.                                                                                               |
| `INVALIDATED`       | The evaluation result exists but cannot be considered valid because of leakage, invalid OOS, unrealistic execution, reproducibility failure, or another protocol violation. |

The following must never be represented as blank, zero, null, or omitted fields:

* `NOT_PERFORMED`
* `NOT_APPLICABLE`
* `INSUFFICIENT_DATA`
* `INVALIDATED`

A missing result must never be interpreted as a successful zero result.

---

# 6. Performance Metrics

The evaluation must calculate, where applicable:

* Total Return
* CAGR
* Annualized Return
* Volatility
* Sharpe Ratio
* Sortino Ratio
* Maximum Drawdown
* Calmar Ratio
* Profit Factor
* Win Rate
* Average Win
* Average Loss
* Number of Trades
* Turnover
* Transaction Costs

Performance metrics must clearly identify the evaluation period:

* IS_Train
* IS_Validate
* OOS
* Full Sample, where applicable

---

# 7. CAGR

Compound Annual Growth Rate:

```text
CAGR = (Ending Equity / Starting Equity) ^ (1 / Years) - 1
```

The calculation must use the actual evaluation period.

The report must state the period used to calculate CAGR.

---

# 8. Sharpe Ratio

Sharpe Ratio measures excess return relative to total return volatility.

Conceptually:

```text
Sharpe = Excess Return / Volatility
```

The evaluation must document:

* return frequency;
* annualization factor;
* risk-free rate;
* volatility calculation;
* whether returns are arithmetic or otherwise transformed;
* treatment of missing observations.

Sharpe values calculated using materially different methodologies must not be compared directly without explanation.

Sharpe alone must never be treated as strategy validation.

---

# 9. Sortino Ratio

Sortino Ratio evaluates return relative to downside deviation.

The evaluation must document:

* target return / MAR;
* downside deviation methodology;
* return frequency;
* annualization methodology.

A Sortino Ratio must not be interpreted without knowing the target / MAR assumption.

---

# 10. Maximum Drawdown

Maximum Drawdown (MDD) measures the largest peak-to-trough decline in equity.

The evaluation should report:

* Maximum Drawdown
* Drawdown Start
* Drawdown Trough
* Drawdown End / Recovery
* Drawdown Duration
* Recovery Duration
* Worst Drawdown Period

Where sufficient data exists, the report should include the complete drawdown distribution rather than only the maximum value.

---

# 11. Calmar Ratio

Calmar Ratio:

```text
Calmar = CAGR / |Maximum Drawdown|
```

Calmar must be interpreted together with:

* sample length;
* drawdown duration;
* return stability;
* OOS performance.

---

# 12. Profit Factor

Profit Factor:

```text
Profit Factor = Gross Profit / Gross Loss
```

Profit Factor must be interpreted together with:

* trade count;
* transaction costs;
* average trade;
* turnover;
* drawdown;
* win rate;
* average win;
* average loss.

A high Profit Factor with very few trades must not be treated as strong evidence automatically.

---

# 13. Return Distribution

Where sufficient observations exist, the evaluation should report:

* mean return;
* median return;
* standard deviation;
* skewness;
* kurtosis;
* tail losses;
* extreme positive returns;
* extreme negative returns.

Non-normal return distributions must be explicitly considered when interpreting Sharpe and other statistical measures.

---

# 14. Risk Analysis

Risk analysis must include, where applicable:

* Maximum Drawdown
* Drawdown Duration
* Recovery Time
* Volatility
* Downside Volatility
* Tail Losses
* Worst Period
* Concentration Risk
* Liquidity Risk
* Leverage Risk
* Risk of Ruin

Risk of Ruin should be evaluated when the strategy's:

* position sizing;
* leverage;
* drawdown profile;
* liquidity;
* tail risk

make it materially relevant.

All assumptions must be explicitly documented.

---

# 15. IS / Validation / OOS Evaluation

The research process must distinguish:

```text
IS_Train
IS_Validate
OOS
```

where the project configuration defines these segments.

OOS data must remain independent from strategy development and parameter selection.

At minimum, IS_Train, IS_Validate and OOS should be compared using:

* Return
* CAGR
* Sharpe
* Sortino
* Maximum Drawdown
* Trade Count
* Turnover

Where applicable, also compare:

* Volatility
* Calmar
* Profit Factor
* Win Rate
* Transaction Costs

The purpose is to identify degradation and generalization behavior.

Degradation does not automatically invalidate a strategy.

However, severe degradation must be reported and investigated.

---

# 16. OOS Integrity

OOS data must not be used for:

* parameter selection;
* strategy selection;
* threshold optimization;
* feature selection;
* model selection;
* post-hoc strategy modification.

Any evidence that OOS information influenced strategy development must trigger:

`INVALIDATED`

for the affected OOS result.

The OOS lock mechanism defined by the project must be respected.

---

# 17. Monte Carlo Analysis

Monte Carlo analysis must use an explicitly declared methodology.

Supported methodologies may include:

* Trade Resampling
* Return Resampling
* Block Bootstrap
* Residual Resampling
* Position-Level Resampling

The exact method used must be documented.

The report should include, where applicable:

* Median CAGR
* 5th percentile CAGR
* 25th percentile CAGR
* 75th percentile CAGR
* 95th percentile CAGR
* Median MDD
* 5th percentile MDD
* 95th percentile MDD
* Probability of Loss
* Probability of Exceeding Historical MDD
* Probability of Negative Final Return

The percentile convention must be documented.

---

# 18. Monte Carlo Reproducibility Requirements

Every Monte Carlo evaluation must record, where applicable:

* Monte Carlo Method
* Number of Simulations
* Random Seed
* Resampling Unit
* Percentile Convention
* Input Sample Definition
* Transaction Cost Treatment
* Position / Exposure Treatment
* Evaluation Period

The report must not describe a result simply as:

> Monte Carlo tested.

It must state:

1. what was resampled;
2. how it was resampled;
3. how many simulations were performed;
4. how randomness was controlled;
5. how percentiles were defined.

If the random seed is intentionally nondeterministic, the reason must be documented and the generated seed must be recorded where reproducibility is required.

---

# 19. Parameter Stability

Parameter Stability evaluates whether strategy performance depends excessively on a narrow optimized parameter combination.

The default parameter-stability neighborhood is approximately:

```text
±20%
```

from the selected parameter value where mathematically and economically meaningful.

The ±20% rule is a default heuristic, not an absolute requirement.

Alternative neighborhoods may be used when:

* the parameter is discrete;
* the parameter has a small integer domain;
* the parameter is bounded;
* the parameter has meaningful economic thresholds;
* percentage-based perturbation is mathematically inappropriate.

Any alternative neighborhood must be explicitly documented.

The evaluation should test whether performance remains acceptable across a reasonable parameter region.

The purpose is to determine whether the strategy has:

* a broad stable region;

or:

* an isolated performance peak.

A broad stable region is stronger evidence than a single optimized point.

---

# 20. Parameter Robustness Threshold

Default robustness threshold:

```text
Sharpe degradation ≤ 30%
```

within the tested neighborhood.

This is a default heuristic rather than an absolute universal law.

A different threshold may be used only if:

1. it is explicitly configured;
2. the reason is documented;
3. it is applied consistently;
4. it is not selected after seeing the final result.

If performance collapses immediately outside the selected parameter region, flag:

`PARAMETER_INSTABILITY`

Parameter instability must be reported as negative evidence.

---

# 21. Walk-Forward Analysis

Walk-Forward Analysis (WFA) must preserve temporal ordering.

Each walk-forward window must identify:

* training period;
* testing period;
* train Sharpe;
* test Sharpe;
* train CAGR;
* test return;
* test MDD;
* trade count;
* relevant execution statistics.

The analysis must examine:

* consistency across windows;
* IS → OOS degradation;
* regime dependence;
* failure windows;
* sample-size limitations.

A strategy that succeeds in only one walk-forward window must be explicitly flagged as weak temporal evidence.

---

# 22. Walk-Forward Efficiency (WFE)

Where Walk-Forward Analysis produces comparable IS and OOS performance, Walk-Forward Efficiency (WFE) may be used to quantify the relationship between out-of-sample and in-sample performance.

The exact WFE formula must be explicitly documented by the implementation.

The report must include, where available:

* WFE Mean
* WFE Median
* WFE Minimum
* WFE Maximum
* WFE Distribution
* WFE Status Counts
* Number of valid WFE windows
* Number of invalid or unstable WFE windows

The median should be reported whenever extreme WFE values materially distort the mean.

WFE values must not be interpreted independently of:

* IS performance;
* OOS performance;
* OOS sample size;
* trade count;
* denominator stability;
* market regime.

If the denominator used by WFE is too small or otherwise unstable, the result must be explicitly flagged.

For example:

```text
UNSTABLE_DENOMINATOR
```

must not be treated as an ordinary valid WFE observation.

An unstable denominator is an evaluation warning, not evidence of strategy quality.

---

# 23. Multiple Testing

Multiple testing must be explicitly considered.

The evaluation must account for the number of hypotheses / strategies / parameter combinations examined during the relevant research process.

The following are materially different:

```text
1 strategy tested
```

and:

```text
10,000 strategies tested
```

The latter creates a substantially different statistical selection problem even if only one final strategy is reported.

The research record must preserve relevant unsuccessful trials.

Unsuccessful trials must not be silently removed to make statistical evidence appear stronger.

---

# 24. Trial Count Governance

Trial Count must represent the relevant research history used to evaluate the selected strategy.

Trial Count must not be inferred from the final report.

The system should distinguish, where available:

* `configured_trials`
* `executed_trials`
* `valid_trials`
* `selected_trials`
* `failed_trials`
* `rejected_trials`

Unsuccessful, rejected, or failed trials must not be silently excluded when they were part of the relevant search or selection process.

The authoritative Trial Count source must come from the experiment / research record system, such as:

* Experiment Registry
* Experiment Records
* Search / Discovery Log
* Configured Trial Record

The final report is a presentation layer.

It must never become the source of truth for Trial Count.

---

# 25. Deflated Sharpe Ratio

Deflated Sharpe Ratio (DSR) adjusts the interpretation of observed Sharpe for issues including:

* multiple testing;
* non-normality;
* sample length;
* variance;
* selection among candidate strategies.

Where applicable, DSR inputs should include:

* observed Sharpe;
* number of relevant trials;
* sample size;
* skewness;
* kurtosis;
* benchmark / expected maximum Sharpe assumption;
* exact DSR implementation.

The implementation and assumptions must be documented.

A strategy selected from:

```text
500 trials
```

must not calculate DSR as though:

```text
Trial Count = 1
```

merely because one strategy appears in the final report.

The DSR trial-count source must be recorded.

DSR must never be presented without sufficient methodological information to reproduce or audit the calculation.

---

# 26. Regime Analysis

Where applicable, strategy performance must be evaluated across objectively defined market regimes.

Possible regime dimensions include:

* bull / bear;
* high / low volatility;
* trending / mean-reverting;
* risk-on / risk-off;
* liquidity conditions;
* macroeconomic regimes.

Regime definitions must be:

1. objective;
2. documented before evaluation where possible;
3. reproducible;
4. not selected post-hoc solely because they make the strategy look better.

The report must identify:

* strongest regime;
* weakest regime;
* performance dispersion;
* trade-count differences;
* risk differences.

Extreme regime dependence must be reported.

Potential failure condition:

`EXTREME_REGIME_DEPENDENCE`

---

# 27. Stress Testing

Where applicable, stress testing should evaluate:

* higher slippage;
* higher transaction costs;
* delayed execution;
* wider spreads;
* reduced liquidity;
* higher volatility;
* missing trades;
* execution errors;
* unfavorable fills.

Stress scenarios must be documented.

The purpose is to determine whether the strategy survives realistic deterioration in execution conditions.

A strategy that depends on highly optimistic execution assumptions must be flagged.

Potential failure condition:

`UNREALISTIC_EXECUTION`

---

# 28. Transaction Cost Sensitivity

At minimum, where relevant, evaluate:

```text
Base Cost
Higher Cost
Severe Cost
```

The exact assumptions must be documented.

The report should identify:

* performance degradation;
* Sharpe degradation;
* trade-count impact;
* turnover impact;
* whether the strategy remains economically viable.

Potential failure condition:

`EXCESSIVE_COST_SENSITIVITY`

---

# 29. Concentration Analysis

The evaluation should identify whether performance is concentrated in:

* one trade;
* a small number of trades;
* one asset;
* one year;
* one month;
* one regime;
* one parameter region;
* one historical event.

Where applicable, report:

* Top 1 contribution;
* Top 5 contribution;
* Best year;
* Worst year;
* Best month;
* Worst month;
* contribution by asset;
* contribution by regime.

High concentration must be treated as a robustness concern.

---

# 30. Equity Curve Analysis

Where sufficient data exists, evaluate:

* equity curve;
* drawdown curve;
* rolling Sharpe;
* rolling return;
* rolling volatility;
* inactivity periods;
* performance deterioration;
* regime dependence;
* unstable risk.

The analysis should identify whether performance is:

* stable;
* episodic;
* concentrated;
* deteriorating;
* dependent on a specific historical period.

---

# 31. Strategy Complexity

The evaluation must consider strategy complexity.

Relevant complexity dimensions include:

* number of rules;
* number of parameters;
* number of indicators;
* number of conditional branches;
* number of optimized components;
* feature count;
* model complexity;
* decision-tree / rule depth where applicable.

Higher complexity generally requires stronger supporting evidence.

Complexity itself is not evidence of failure.

However, a highly complex strategy with weak OOS and statistical evidence must not be treated as robust merely because its IS backtest is strong.

---

# 32. Failure Conditions

The following conditions must be explicitly checked.

```text
DATA_LEAKAGE
LOOKAHEAD_BIAS
INVALID_OOS
UNREALISTIC_EXECUTION
UNRECORDED_TRIALS
PARAMETER_INSTABILITY
EXTREME_REGIME_DEPENDENCE
EXCESSIVE_COST_SENSITIVITY
NON_REPRODUCIBLE_RESULT
```

If a failure condition is detected:

1. investigate the issue;
2. identify affected results;
3. invalidate affected evidence where appropriate;
4. rerun the affected evaluation after correction.

The response to a failure condition must not be:

> reinterpret the result until it appears acceptable.

---

# 33. Reproducibility

A frozen experiment should reproduce core evaluation results within a predefined tolerance.

The reproducibility record should include:

* Experiment ID
* Strategy Version
* Code Version
* Data Version
* Configuration Version
* Random Seed where applicable
* Evaluation Tier
* Trial Count
* Evaluation Method Versions
* Core Output Hashes where applicable

A reproducibility failure must trigger:

`NON_REPRODUCIBLE_RESULT`

unless the source of nondeterminism is explicitly documented and accepted by project protocol.

---

# 34. Reproducibility Check

Where a rerun is possible, the system should compare:

* total return;
* CAGR;
* Sharpe;
* Sortino;
* MDD;
* trade count;
* turnover;
* relevant statistical outputs.

The acceptable numerical tolerance must be defined by the implementation.

If the difference exceeds the defined tolerance, the result must be investigated.

---

# 35. Evidence Hierarchy

Evidence should be considered in the following order:

```text
Data Integrity
      ↓
OOS Integrity
      ↓
OOS Performance
      ↓
Robustness
      ↓
Statistical Validity
      ↓
Economic Rationale
      ↓
Historical Performance
```

A severe failure at a higher level cannot be compensated for merely by strong evidence at a lower level.

For example:

* Excellent IS return cannot compensate for invalid OOS.
* High Sharpe cannot compensate for severe parameter instability.
* Strong historical performance cannot compensate for data leakage.
* Strong return cannot compensate for unrealistic execution assumptions.

This hierarchy is interpretive.

It must not be converted into arbitrary point weights unless a separate project configuration explicitly defines such a scoring system.

---

# 36. Evidence Assessment

Final evidence assessment should include:

* Performance Evidence
* Risk Evidence
* OOS Evidence
* Robustness Evidence
* Statistical Evidence
* Execution Evidence
* Reproducibility Evidence

For each dimension, the allowed evidence-strength labels are:

```text
Strong Evidence
Moderate Evidence
Weak Evidence
Insufficient Evidence
```

These labels describe the strength of available evidence.

They do NOT mean:

* probability of future profit;
* expected return;
* investment recommendation;
* overall strategy quality score.

No simplistic overall strategy score should be produced unless explicitly required by project configuration.

---

# 37. Evidence vs Prediction

The final report must distinguish:

### Historical Observation

What happened in the tested historical data.

### Statistical Evidence

What the statistical tests indicate about uncertainty and selection.

### Interpretation

A reasoned interpretation of observed behavior.

### Hypothesis

A proposed explanation that requires further evidence.

### Limitation

What the research cannot establish.

The report must never transform:

```text
Historical Backtest Result
```

into:

```text
Guaranteed Future Performance
```

---

# 38. Minimum Evaluation Set

For a strategy that reaches candidate-level evaluation, the minimum evaluation set is:

* CAGR
* Annualized Return
* Volatility
* Sharpe
* Sortino
* MDD
* Calmar
* Trade Count
* Transaction Costs
* IS / Validation / OOS
* Monte Carlo
* Parameter Stability
* Walk-Forward Analysis
* Trial Count
* DSR

For MAJOR_CANDIDATE and FINAL_CANDIDATE strategies, the applicable robustness and statistical requirements defined above must also be completed.

---

# 39. Metric Interpretation Rules

Metrics must not be interpreted independently.

Examples:

### Sharpe ↑ + MDD ↑↑

Higher Sharpe does not necessarily mean lower practical risk if drawdown increased materially.

### IS ↑↑ + OOS ↓↓

Strong optimization results combined with severe OOS degradation may indicate overfitting or regime dependence.

### Sharpe ↑ + DSR Weak

The observed Sharpe may be less statistically persuasive after accounting for multiple testing.

### Sharpe High + Parameter Stability Poor

A high Sharpe concentrated in a narrow parameter region may indicate parameter overfitting.

### High Return + High Turnover

High return must be interpreted together with transaction costs and execution sensitivity.

### High Profit Factor + Very Low Trade Count

Small-sample uncertainty must be considered.

---

# 40. Negative Evidence

Negative evidence must not be omitted.

The evaluation must report:

* weak periods;
* losing periods;
* worst drawdowns;
* OOS degradation;
* unstable parameters;
* unstable WFE;
* weak regimes;
* cost sensitivity;
* execution sensitivity;
* concentration;
* statistical uncertainty;
* failed trials where relevant.

The final report must not present only favorable metrics.

---

# 41. Limitations

Every final evaluation must explicitly state relevant limitations, including where applicable:

* limited sample size;
* short OOS period;
* low trade count;
* limited market regimes;
* incomplete cost assumptions;
* liquidity limitations;
* data limitations;
* model assumptions;
* parameter uncertainty;
* multiple testing;
* non-stationarity;
* execution uncertainty.

---

# 42. Evaluation Output Contract

Every completed strategy evaluation must produce machine-readable evaluation outputs sufficient for independent report generation.

At minimum, the evaluation output should expose structured fields for the following.

## 42.1 Performance

```text
total_return
cagr
annualized_return
volatility
sharpe
sortino
calmar
profit_factor
win_rate
average_win
average_loss
trade_count
turnover
transaction_costs
```

---

## 42.2 Risk

```text
max_drawdown
max_drawdown_duration
recovery_period
worst_period
tail_loss_metrics
```

---

## 42.3 Data / Split Integrity

```text
data_version
configuration_version
strategy_version
experiment_id
evaluation_tier
is_train_period
is_validate_period
oos_period
oos_integrity_status
```

#### 42.3.1 `oos_integrity_status` — controlled enumeration

**Status:** Ratified. This section formalises a vocabulary that was already in use; it does
not change any historical artifact and does not require re-running any historical experiment.

`oos_integrity_status` reports whether the OOS window is contaminated by **evaluation
governance / boundary** problems. It is **not** a metric-computation status, and it is
**not** a substitute for the research-window boundary check. It must be exactly one of:

```text
OK              no locked-segment (governance) contamination
VIOLATION       the window intersects a locked research segment;
                the window must not be used as OOS evidence
NOT_ASSESSED    contamination could not be determined
                (e.g. the locked-segment declaration is unavailable)
```

Rules:

1. The token set is **closed**. Implementations must not invent a second vocabulary,
   alias these tokens, or reuse near-neighbour status/metric reason codes in their place.
2. `VIOLATION` is produced if and only if the window intersects a segment whose
   declaration sets `read_allowed_research_phase = false` (in this project: `OOS`).
   The accompanying machine-readable reason is the registered reason code
   `OOS_BOUNDARY_VIOLATION`.
3. `VIOLATION` implies the window is not eligible as OOS evidence.
   The converse does **not** hold: a window may violate the research-window boundary
   definition while being free of governance contamination — that case is `OK`.
   Neither dimension may be inferred from the other.
4. `NOT_ASSESSED` must not be silently folded into `OK`.
5. The machine-readable definition lives in `quantlab.evaluation.wfa`
   (`OOS_INTEGRITY_STATUSES`), which is the single source of truth for these tokens.

---

## 42.4 Statistical Evaluation

```text
trial_count
configured_trials
executed_trials
valid_trials
selected_trials
failed_trials
rejected_trials

dsr
dsr_method
dsr_trial_count_source

monte_carlo_status
monte_carlo_method
monte_carlo_simulations
monte_carlo_seed
monte_carlo_resampling_unit
monte_carlo_percentile_convention
```

---

## 42.5 Robustness

```text
parameter_stability_status
parameter_stability_results

walk_forward_status
walk_forward_windows

wfe_status
wfe_mean
wfe_median
wfe_min
wfe_max
wfe_distribution
wfe_status_counts

regime_analysis_status
stress_test_status
cost_sensitivity_status
concentration_analysis_status
```

---

## 42.6 Reproducibility

```text
code_version
data_version
configuration_version
strategy_version
random_seed
reproducibility_status
```

---

## 42.7 Failure / Evidence

```text
failure_conditions
invalidation_flags
evidence_assessment
evaluation_status
```

If an output is unavailable, its evaluation status must be explicit.

The report-generation layer must consume these evaluation outputs rather than independently inventing or silently correcting evaluation results.

---

# 43. Final Report Structure

The final research report should contain:

1. Executive Summary
2. Research Question
3. Strategy Hypothesis
4. Strategy Description
5. Data
6. Data Integrity
7. IS / Validation / OOS Split
8. Strategy Parameters
9. Backtest Methodology
10. Performance Metrics
11. Risk Metrics
12. IS vs OOS
13. Monte Carlo Analysis
14. Parameter Stability
15. Walk-Forward Analysis
16. Regime Analysis
17. Stress Testing
18. Multiple Testing
19. DSR
20. Concentration Analysis
21. Failure Modes
22. Limitations
23. Reproducibility
24. Evidence Assessment
25. Conclusion

The exact report-generation prompt may further specify formatting and presentation requirements.

---

# 44. Performance Table

The final report should include, where applicable:

| Metric            | IS_Train | IS_Validate | OOS |
| ----------------- | -------: | ----------: | --: |
| CAGR              |          |             |     |
| Annualized Return |          |             |     |
| Volatility        |          |             |     |
| Sharpe            |          |             |     |
| Sortino           |          |             |     |
| MDD               |          |             |     |
| Calmar            |          |             |     |
| Profit Factor     |          |             |     |
| Trade Count       |          |             |     |
| Turnover          |          |             |     |
| Transaction Costs |          |             |     |

The exact metrics available depend on the evaluation output.

The report must clearly distinguish the evaluation periods.

---

# 45. Statistical Section

The statistical evaluation section must state:

* Trial Count
* Trial Count Source
* DSR
* DSR Method
* Monte Carlo Method
* Number of Monte Carlo Simulations
* Random Seed
* Monte Carlo Results
* Parameter Stability
* Walk-Forward Results
* WFE where applicable

If an evaluation was not performed, state:

```text
NOT_PERFORMED
```

and provide the reason.

If it cannot be performed because of insufficient data:

```text
INSUFFICIENT_DATA
```

and provide the reason.

If it does not logically apply:

```text
NOT_APPLICABLE
```

and provide the reason.

---

# 46. Failure Analysis

The final report must analyze:

* Worst Period
* Worst Drawdown
* Weakest Regime
* Parameter Sensitivity
* Cost Sensitivity
* OOS Degradation
* Potential Biases
* Concentration
* Execution Risks

Negative evidence must not be omitted.

---

# 47. Audit Trail

Every final evaluation must include:

```text
Experiment ID
Strategy Version
Data Version
Configuration Version
Code Version
Evaluation Tier
Trial Count
Evaluation Status
```

Where applicable also include:

```text
Monte Carlo Seed
Random Seed
WFE Method
DSR Method
Evaluation Method Version
Output Hashes
```

The audit trail must allow an independent reviewer to identify the exact experiment that generated the reported evidence.

---

# 48. Agent Governance

The evaluation Agent may:

* execute approved evaluation procedures;
* calculate metrics;
* analyze documented results;
* generate structured evaluation outputs;
* generate the final research report;
* identify warnings and failure conditions.

The evaluation Agent must not:

1. change human-approved research dates;
2. change human-approved time ranges;
3. change OOS boundaries;
4. modify the OOS lock;
5. redefine Trial Count to improve statistical evidence;
6. omit negative evidence;
7. silently replace `NOT_PERFORMED` with zero, null, or a favorable interpretation;
8. modify evaluation methodology after observing results in order to improve the outcome;
9. select evaluation settings because they improve the final result;
10. use the final report as the source of truth for experiment history;
11. silently change configuration values that require human approval;
12. use OOS information to select or modify the strategy;
13. silently correct or rewrite experimental results.

---

# 49. Human-Controlled Research Configuration

Research design parameters that are explicitly designated as human-controlled must remain under human control.

This includes, where designated by project configuration:

* research start date;
* research end date;
* IS period;
* Validation period;
* OOS period;
* Walk-Forward boundaries;
* research timeframe;
* evaluation windows;
* other human-approved research scope parameters.

The Agent may generate configuration templates, schemas, validation code, and baseline configuration structure.

The Agent must not autonomously:

* invent research dates;
* fill unapproved research dates;
* change approved research dates;
* invoke experiments using unapproved research dates;
* overwrite human-approved configuration values.

A configuration containing missing or unapproved human-controlled values must be treated as incomplete rather than automatically filled by the Agent.

---

# 50. Configuration Governance

Configuration is part of the research evidence.

Every experiment must identify:

```text
Configuration Version
```

The evaluation must use the configuration that was approved for that experiment.

Any configuration modification that materially changes:

* research period;
* split;
* evaluation methodology;
* strategy parameters;
* execution assumptions;
* transaction costs;
* statistical assumptions

must create a new configuration version or otherwise produce an auditable version change.

Silent configuration mutation is prohibited.

---

# 51. Data Leakage and Lookahead

Any detected:

* future data access;
* lookahead;
* future-derived feature;
* future-derived label leakage;
* OOS contamination;
* post-hoc parameter selection using OOS;

must be treated as a serious evaluation failure.

Affected evidence must be marked:

```text
INVALIDATED
```

where appropriate.

Potentially valid unaffected evidence must be clearly separated from invalidated evidence.

---

# 52. Execution Realism

Backtests must document execution assumptions including, where applicable:

* entry timing;
* exit timing;
* order type;
* slippage;
* spread;
* commissions;
* fees;
* market impact;
* liquidity;
* partial fills;
* delayed execution;
* unavailable prices.

Unrealistic assumptions must be explicitly flagged.

Potential failure condition:

```text
UNREALISTIC_EXECUTION
```

---

# 53. Research History Integrity

The evaluation system must preserve sufficient information about the research process to determine:

* how many candidates were tested;
* how many trials failed;
* how many were rejected;
* how the final strategy was selected;
* whether OOS information influenced selection;
* what configuration was used;
* what data version was used.

The final strategy must not be evaluated in isolation from relevant research history when statistical correction depends on that history.

---

# 54. No Self-Validation Through Report Generation

The report-generation Agent must not be treated as the authority that determines whether its own strategy is statistically valid.

Strategy generation and evaluation must remain logically separated.

The evaluation layer must consume:

* Strategy Code
* Experiment Record
* Configuration
* Data Metadata
* Backtest Outputs
* Evaluation Outputs
* Research History

The final report is a presentation and interpretation layer.

It is not the primary source of experimental truth.

---

# 55. Reproducible Research Principle

A frozen experiment should be reproducible from:

```text
Experiment ID
+
Strategy Version
+
Data Version
+
Configuration Version
+
Code Version
+
Random Seeds
+
Evaluation Method Versions
```

A reviewer should be able to determine:

1. what was tested;
2. on what data;
3. under what configuration;
4. with what strategy version;
5. how many trials were performed;
6. how the strategy was selected;
7. how evaluation metrics were calculated;
8. whether the result can be reproduced.

---

# 56. Core Non-Negotiable Rules

The following rules are mandatory.

### Rule 1

Sharpe alone never validates a strategy.

### Rule 2

OOS must remain separate from strategy development and selection.

### Rule 3

Monte Carlo methodology must be disclosed.

### Rule 4

Parameter stability must be tested for candidate-level strategies.

### Rule 5

Walk-Forward Analysis must preserve temporal ordering.

### Rule 6

Trial Count must include relevant unsuccessful trials.

### Rule 7

DSR must account for relevant multiple-testing history.

### Rule 8

Transaction costs and execution assumptions must be explicit.

### Rule 9

Data leakage invalidates affected evidence.

### Rule 10

Evidence must be distinguished from prediction.

### Rule 11

Missing evaluation results must have an explicit status.

### Rule 12

Evaluation methodology must not be changed after observing results solely to improve the evidence.

### Rule 13

Human-approved research dates and research ranges must not be autonomously changed by the Agent.

### Rule 14

The final report must not become the source of truth for experiment history or Trial Count.

### Rule 15

Negative evidence must not be omitted.

---

# 57. Final Evidence Principle

The objective of evaluation is not to produce the prettiest backtest.

The objective is to establish whether the available evidence is:

* credible;
* statistically interpretable;
* robust;
* reproducible;
* economically meaningful;
* resistant to obvious overfitting;
* consistent with realistic execution.

The final conclusion must reflect the strength and limitations of the evidence.

A strategy may have strong historical performance while still having weak statistical evidence.

A strategy may have strong OOS performance while still having parameter instability.

A strategy may have strong Sharpe while having poor drawdown characteristics.

A strategy may be statistically strong while having unrealistic execution assumptions.

These dimensions must remain separate.

The evaluation system must therefore answer:

> **Why does the strategy appear to work?**

> **How could it have failed?**

> **How much research was performed before selecting it?**

> **How robust is the observed behavior?**

> **What uncertainty remains?**

The goal is credible evidence, not a guaranteed prediction of future profitability.

---

# 58. Evaluation Contract Summary

The complete evaluation contract can be summarized as:

```text
Human-approved Research Scope
        ↓
Frozen Data
        ↓
Strategy
        ↓
Backtest
        ↓
Performance
        ↓
Risk
        ↓
IS / Validation / OOS
        ↓
Monte Carlo
        ↓
Parameter Stability
        ↓
Walk-Forward
        ↓
WFE
        ↓
Regime
        ↓
Stress / Cost / Execution
        ↓
Multiple Testing
        ↓
Trial Count
        ↓
DSR
        ↓
Concentration
        ↓
Failure Analysis
        ↓
Reproducibility
        ↓
Evidence Assessment
        ↓
Final Report
```

At every stage:

```text
No Silent Changes
No OOS Contamination
No Hidden Trial Removal
No Invented Results
No Missing Negative Evidence
No Post-hoc Methodology Changes
No Autonomous Research-Date Selection
No Self-Validation Through Reporting
```

The final output is an evidence record, not a prediction.
