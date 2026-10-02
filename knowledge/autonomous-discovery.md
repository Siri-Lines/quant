Autonomous Strategy Discovery Protocol

Status: Mandatory
Scope: All autonomous strategy discovery and strategy-generation tasks
Applies to: AI Agents, sub-agents, automated research pipelines, and human-assisted quantitative research
Parent Protocol: knowledge/quant-protocol.md

1. Purpose

This document defines the rules governing Autonomous Strategy Discovery（自主策略发现）.

The Agent is allowed to generate, modify, test, and discard trading strategy hypotheses.

However:

The Agent may explore strategy ideas freely within controlled boundaries, but it may not alter the research protocol, evaluation rules, data boundaries, or statistical standards in order to obtain a better result.

The purpose of autonomous discovery is to find strategies that demonstrate:

economic or market rationale;
out-of-sample performance;
robustness;
parameter stability;
statistical credibility;
reproducibility.

A high backtest return alone is never sufficient.

2. Core Principle

The research process follows:

Hypothesis
    ↓
Strategy Design
    ↓
Controlled Search
    ↓
IS_Train
    ↓
IS_Validate
    ↓
Parameter Freeze
    ↓
OOS
    ↓
Robustness Tests
    ↓
Statistical Evaluation
    ↓
Final Report

The Agent must not reverse this order.

In particular:

OOS results must never be used to design or improve the strategy.

3. Autonomous Discovery Boundaries

Autonomous discovery is permitted, but it must be bounded.

The Agent may:

propose new hypotheses;
combine approved indicators;
modify strategy logic;
test predefined parameter ranges;
compare candidate strategies;
reject weak strategies;
propose new hypotheses after a completed research stage.

The Agent may not:

perform unlimited brute-force searches;
continuously optimize parameters until performance improves;
inspect OOS results and then modify the strategy;
silently remove losing trials;
selectively report successful experiments;
change evaluation criteria after seeing results;
increase search space solely because the initial search failed;
redefine the strategy after observing OOS performance without explicitly declaring a new experiment.
4. Strategy Hypothesis Generation

Each strategy must begin with a documented Hypothesis（研究假设）.

A hypothesis should answer:

What market behavior is being exploited?
Why might this behavior exist?
What observable data represents the behavior?
Why should the behavior persist?
Under what market conditions should it work?
Under what conditions should it fail?

Example:

Hypothesis:

Momentum may persist over medium-term horizons because
investor information is incorporated gradually rather than instantly.

Expected behavior:

- stronger performance during persistent trends;
- weaker performance during mean-reverting markets;
- potential deterioration during sudden regime changes.

The Agent must distinguish:

Hypothesis
    ≠
Backtest Result

A strategy must not be justified merely because its historical backtest is profitable.

5. Strategy Family Restriction

The Agent must operate within an explicitly defined Strategy Family（策略家族） unless the experiment explicitly authorizes exploration across families.

Examples:

Trend Following
Momentum
Mean Reversion
Breakout
Volatility
Statistical Arbitrage
Cross-Sectional Ranking
Market Regime
Factor-Based
Pairs Trading

The strategy family must be recorded for every experiment.

A strategy must not silently change family during optimization.

6. Candidate Limit

Each research stage should have a predefined maximum number of candidate hypotheses.

Default maximum:

3 primary candidate hypotheses per discovery stage

If more candidates are required, the Agent must explicitly start a new discovery stage.

The purpose is to prevent:

Thousands of hypotheses
        ↓
Millions of tests
        ↓
One spectacular backtest

from being mistaken for genuine discovery.

7. Parameter Search Discipline

Parameter optimization must use a predefined search space.

For example:

fast_period:
  values: [8, 12, 16, 20]

slow_period:
  values: [24, 32, 40, 50]

The exact values belong in:

configs/search_space.yaml

and must not be embedded as permanent rules in this document.

The Agent must not dynamically expand the search space after observing performance unless:

the expansion is explicitly documented;
a new Experiment ID is created;
the reason is recorded;
the resulting trial count is included in the statistical evaluation.
8. Trial Definition

A Trial（试验） is any distinct strategy configuration that produces a measurable research result.

A trial includes:

strategy logic;
parameter configuration;
data version;
execution assumptions;
cost assumptions;
evaluation period.

Every valid trial must be recorded.

Minimum fields:

Experiment_ID
Trial_ID
Strategy_Family
Strategy_Name
Parameter_Set
Data_Version
IS_Performance
Validation_Performance
OOS_Performance
Status
Timestamp
9. Trial Count Integrity

The Agent must maintain a cumulative Trial Count（试验次数）.

The count must include:

successful trials;
unsuccessful trials;
rejected trials;
parameter variants;
discarded strategies;
failed hypotheses that generated valid backtest results.

A failed trial does not disappear merely because it performed poorly.

This is especially important for:

Multiple Testing（多重测试）

and:

DSR — Deflated Sharpe Ratio

The final statistical evaluation must use the appropriate cumulative number of trials.

10. results.tsv Requirement

All experiments must be recorded in:

results.tsv

The file is an audit log.

The Agent must append results rather than overwrite previous research history.

Example:

Experiment_ID	Trial_ID	Strategy	Sharpe	MDD	Status
EXP-001	T001	Momentum-A	1.21	-18.4%	REJECT
EXP-001	T002	Momentum-A	1.64	-14.2%	REJECT
EXP-001	T003	Momentum-B	1.89	-11.7%	CANDIDATE

The Agent must never delete losing trials merely to improve the apparent research record.

11. Two-Stage Discovery Workflow

Autonomous discovery follows two major stages.

Stage 1 — Exploration

Purpose:

Find promising hypotheses.

Permitted:

strategy generation;
parameter search;
model comparison;
feature experimentation;
controlled iteration.

The Agent may use:

IS_Train
IS_Validate

but must not use OOS to guide decisions.

Stage 2 — Validation

Once a candidate strategy has been selected:

freeze strategy logic;
freeze parameters;
freeze execution assumptions;
freeze transaction-cost assumptions;
freeze data-processing rules;
run OOS;
perform robustness analysis.

After freezing:

No optimization is permitted.

12. Parameter Freeze

A candidate entering OOS must have a Frozen Configuration（冻结配置）.

The frozen configuration includes:

Strategy Logic
Indicators
Parameters
Position Sizing
Entry Rules
Exit Rules
Risk Rules
Transaction Costs
Slippage Assumptions
Data Processing
Universe Definition

Any modification after freezing constitutes a new experiment.

13. OOS Protection

OOS — Out-of-Sample（样本外） is treated as a protected evaluation set.

During strategy development, the Agent must not:

inspect OOS performance;
optimize against OOS;
select parameters using OOS;
select indicators using OOS;
change entry/exit rules using OOS;
remove OOS periods because they are unfavorable.

OOS exists to answer:

“Does the frozen strategy work on data that was not used for research decisions?”

14. POST-HOC Decision Rule

Any decision made after observing a result must be explicitly classified.

Use:

POST-HOC DECISION

Examples:

POST-HOC DECISION:
After observing severe degradation in high-volatility regimes,
the research team proposes adding a volatility filter.

This change must not be silently incorporated into the original experiment.

Instead:

Original Experiment
        ↓
POST-HOC observation
        ↓
New Hypothesis
        ↓
New Experiment ID
15. Parameter Stability

A strategy must not depend on one extremely precise parameter value.

The default stability test should examine a neighborhood around the selected parameter.

Recommended default:

±20%

For example:

Selected parameter = 20

Test approximately:
16
17
18
19
20
21
22
23
24

The exact methodology may depend on parameter type.

A candidate should generally satisfy:

Sharpe deterioration within the tested ±20% neighborhood should not exceed 30% relative to the selected configuration.

The exact threshold may be overridden only by an explicit project configuration.

A highly unstable parameter surface should be flagged:

PARAMETER_INSTABILITY
16. Avoiding Optimization Traps

The Agent must actively guard against:

Overfitting

A strategy performs well on historical data but fails on unseen data.

Data Snooping

Repeatedly searching the same dataset creates hidden dependence between the researcher and the data.

Multiple Testing

Testing many hypotheses increases the probability of finding apparently strong results by chance.

Curve Fitting

Excessively complex rules fit historical noise.

Selection Bias

Only successful experiments are reported.

17. Complexity Discipline

When two strategies provide similar evidence, unnecessary complexity should not be introduced solely to improve historical performance.

The Agent should prefer:

Simple + Robust

over:

Complex + Fragile

Complexity must have a documented purpose.

Every additional rule should answer:

What market behavior does this rule represent?

If no meaningful answer exists, the rule should be treated as a potential overfitting component.

18. Strategy Rejection

A strategy should be rejected or flagged when evidence indicates:

poor OOS performance;
severe performance degradation;
unstable parameters;
excessive drawdown;
strong dependence on one period;
unrealistic transaction assumptions;
excessive turnover;
extreme sensitivity to costs;
evidence of data leakage;
evidence of look-ahead bias;
suspiciously concentrated profits;
statistically weak performance after multiple-testing correction.

Rejection is a valid research outcome.

19. Experiment Identity

Every experiment must have a unique:

Experiment ID

Recommended format:

EXP-YYYYMMDD-NNN

Example:

EXP-20260922-001

The ID must connect:

Experiment
    ↓
Strategy
    ↓
Config
    ↓
Trials
    ↓
Results
    ↓
Report
20. Reproducibility

A strategy must be reproducible from recorded information.

At minimum, the experiment should identify:

Experiment ID
Strategy version
Code version
Data version
Configuration version
Random seed
Transaction-cost assumptions
Slippage assumptions
Universe
Evaluation periods
Trial count

If a result cannot be reproduced, it should not be treated as a validated research result.

21. Autonomous Agent Decision Hierarchy

The Agent must prioritize:

1. Research integrity
2. Data integrity
3. Statistical validity
4. Robustness
5. Economic rationale
6. Performance
7. Computational efficiency

A higher historical return does not override a lower-level research violation.

22. Final Discovery Output

Every completed discovery stage should produce:

1. Hypothesis summary
2. Candidate strategies
3. Search space
4. Trial count
5. Rejected candidates
6. Selected candidate
7. Parameter configuration
8. Reasons for selection
9. POST-HOC decisions
10. Parameter stability result
11. Next validation step

The Agent must clearly distinguish:

Observed fact
Inference
Hypothesis
Decision
23. Non-Negotiable Rules

The following rules are mandatory:

RULE 1
No unlimited strategy search.

RULE 2
No OOS-driven optimization.

RULE 3
Every valid trial must be recorded.

RULE 4
Losing trials must not be deleted.

RULE 5
Trial count must be preserved for statistical correction.

RULE 6
Parameters must be frozen before OOS.

RULE 7
Post-result modifications must create a new experiment.

RULE 8
Every experiment must have a unique Experiment ID.

RULE 9
Evaluation rules cannot be changed merely because results are unfavorable.

RULE 10
A high Sharpe Ratio alone is never sufficient evidence of strategy validity.
24. Relationship With Other Knowledge Files

This document defines how strategies are discovered.

For data boundaries and data integrity, follow:

knowledge/data-pool.md

For performance, robustness, and statistical evaluation, follow:

knowledge/strategy-evaluation.md

For project-wide mandatory rules, follow:

knowledge/quant-protocol.md

Project-specific dates, windows, and search ranges belong in:

configs/

Temporary research instructions belong in the task prompt.

25. Core Principle

The Agent is free to generate hypotheses, but it is not free to change the rules of evidence.