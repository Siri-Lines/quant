Data Pool and Dataset Governance Protocol

Status: Mandatory
Scope: All quantitative research, backtesting, validation, and strategy discovery
Parent Protocol: knowledge/quant-protocol.md

1. Purpose

This document defines how quantitative research data must be:

stored;
classified;
accessed;
versioned;
split;
audited;
protected from leakage.

The primary objective is to ensure that backtest results represent a legitimate simulation of information available at the time of trading.

2. Core Principle

The Agent must treat data as a controlled research resource.

The fundamental rule is:

A strategy may only use information that would have been available at the exact decision timestamp being simulated.

Historical availability is more important than the date on which a dataset was downloaded.

3. Dataset Layers

The research dataset is divided into:

IS_Train
IS_Validate
OOS

Where:

IS_Train — In-Sample Training

Used for:

strategy development;
feature selection;
initial parameter search;
hypothesis testing.
IS_Validate — In-Sample Validation

Used for:

candidate comparison;
parameter selection;
model refinement within the allowed research stage.
OOS — Out-of-Sample

Used only for:

final validation;
unbiased performance estimation;
robustness evaluation.
4. Three-Way Split

The default conceptual structure is:

Historical Data
│
├── IS_Train
│      ↓
│   Discovery
│
├── IS_Validate
│      ↓
│   Selection / Refinement
│
└── OOS
       ↓
    Final Test

The exact dates belong in:

configs/split_config.yaml

and must not be hard-coded into this document.

5. OOS Lock

OOS is a protected data zone.

During strategy development, the Agent must not use OOS for:

feature selection;
parameter optimization;
strategy selection;
threshold selection;
stop-loss optimization;
take-profit optimization;
universe selection;
regime identification;
rule modification.

OOS may only be accessed during an explicitly declared validation stage.

6. OOS Access Protocol

Before accessing OOS, the Agent must confirm:

Strategy Logic = Frozen
Parameters = Frozen
Data Processing = Frozen
Execution Assumptions = Frozen
Transaction Costs = Frozen
Universe = Frozen
Experiment ID = Assigned

Only after these conditions are satisfied may OOS testing begin.

7. Data Leakage

Data Leakage（数据泄漏） occurs when information unavailable at the decision point enters the strategy.

Common examples:

Future price
Future earnings
Future financial statement revisions
Future index membership
Future corporate actions
Future analyst revisions
Future classification labels
Future volatility

Any leakage invalidates the affected result.

8. Look-Ahead Bias

Look-Ahead Bias（前视偏差） occurs when future information is accidentally used in a historical decision.

Examples:

Incorrect:

signal = close > future_adjusted_value

Incorrect:

Using today's closing price to execute at today's opening price.

Correct simulation must respect the information timestamp and execution timestamp.

9. Timestamp Discipline

Every market observation should conceptually have:

Observation Timestamp
Decision Timestamp
Execution Timestamp

The strategy must only access information available by the decision timestamp.

For example:

09:30
Market opens

10:00
Signal generated

10:01
Order submitted

10:02
Execution

The simulation must not allow information from 10:02 to influence a decision at 10:00.

10. Fundamental Data

Fundamental data requires special treatment because:

Economic Period
    ≠
Publication Date
    ≠
Data Availability Date

A financial statement describing Q1 does not necessarily become tradable information on the final day of Q1.

The backtest must use the date on which the information became publicly available.

When possible, use:

as-of date

or equivalent point-in-time metadata.

11. Corporate Actions

The dataset must explicitly document treatment of:

stock splits;
reverse splits;
dividends;
rights issues;
mergers;
delistings;
ticker changes;
share-count changes.

The Agent must distinguish between:

Adjusted Price

and:

Tradable Historical Price

Adjusted data is useful for certain return calculations but can create errors if used as though it represented information known at the time.

12. Survivorship Bias

Survivorship Bias（幸存者偏差） occurs when the historical universe contains only securities that survived until today.

Example:

Current S&P 500 constituents

used to test a strategy over a long historical period may produce biased results.

When appropriate, the research universe should be:

Point-in-Time Universe

meaning the membership of the universe is reconstructed as it existed at each historical date.

13. Delisted Securities

When the research question requires realistic historical portfolio simulation, delisted securities should not automatically disappear from the dataset.

Their historical existence and eventual exit must be handled appropriately.

Ignoring failed securities can artificially improve historical results.

14. Missing Data

Missing data must not automatically be interpreted as:

0

or:

No Signal

The Agent must determine whether missingness represents:

data error;
market closure;
security suspension;
unavailable fundamental information;
actual zero value.

The handling method must be recorded.

15. Data Quality Audit

Before running a major experiment, the Agent should check:

Missing values
Duplicate rows
Timestamp ordering
Impossible prices
Negative prices where impossible
Abnormal returns
Trading-calendar consistency
Corporate-action consistency
Ticker mapping
Symbol changes
Delistings
Data gaps

The audit result must be recorded.

16. Data Versioning

Every research run should identify a:

Data Version

Example:

DATA-20260922-V01

If the underlying data changes materially, a new version must be created.

A result generated using one data version must not silently be represented as though it came from another.

17. Data Directory Convention

The exact physical path is project configuration rather than permanent knowledge.

A recommended structure is:

data/
│
├── raw/
│
├── cleaned/
│
├── processed/
│
├── point_in_time/
│
└── metadata/

Definitions:

raw/

Original downloaded or imported data.

cleaned/

Data after basic quality correction.

processed/

Research-ready derived datasets.

point_in_time/

Datasets explicitly designed to preserve historical information availability.

metadata/

Data dictionaries, source information, timestamps, and version information.

18. Feature Engineering

Features must respect temporal causality.

If a feature at time t uses:

x[t]

that information must genuinely be available at the decision time.

Rolling calculations must be carefully aligned.

Example:

20-day moving average at t

must not accidentally include:

t+1
19. Train / Validation / OOS Contamination

The Agent must prevent indirect contamination.

Examples include:

normalization fitted on the entire dataset;
feature scaling using future observations;
imputation using future information;
feature selection using OOS;
selecting assets based on future survival;
tuning thresholds using OOS.

Preprocessing must respect the same temporal split as the strategy.

20. Transaction Costs

Every realistic strategy evaluation should define:

Commission
Spread
Slippage
Market Impact
Borrow Cost
Financing Cost
Other Relevant Fees

Not every strategy requires every component, but assumptions must be explicit.

Transaction costs belong to the experiment configuration.

21. Slippage

Slippage（滑点） represents the difference between the theoretical execution price and the actual achievable execution price.

A strategy that only works under zero-slippage assumptions should be treated as potentially fragile.

Cost sensitivity should be evaluated where relevant.

22. Liquidity

The Agent should consider whether the strategy's simulated orders are realistically executable.

Relevant variables include:

Average Daily Volume
Bid-Ask Spread
Turnover
Position Size
Market Impact
Participation Rate

A strategy should not be considered robust merely because its historical signal is profitable if the required execution is unrealistic.

23. Market Calendar

The backtest must use the appropriate trading calendar.

It must correctly handle:

weekends;
holidays;
half-days;
market closures;
time zones;
daylight-saving changes where relevant.

Timestamp mismatches can create artificial signals.

24. Multiple Assets

When testing multiple securities, the Agent must define:

Universe
Rebalance Frequency
Ranking Method
Missing Security Handling
Delisting Handling
Position Limits
Liquidity Constraints

The universe must be defined independently of future performance.

25. Data Access Logging

For major research experiments, the Agent should record:

Dataset
Version
Time Range
Features
Universe
Processing Pipeline
Split Configuration

The purpose is to establish a reproducible audit trail.

26. OOS Reset Rule

After an OOS result has been observed, the original OOS period should be considered contaminated for further optimization.

If the Agent changes the strategy based on that result:

OOS Result
    ↓
Observation
    ↓
New Hypothesis
    ↓
New Experiment

The original OOS result must not be presented as independent evidence for the modified strategy.

27. Walk-Forward Data Governance

For Walk-Forward Analysis（滚动前向分析）, each training period must precede its validation/test period.

Conceptually:

Train ────────► Test
     Train ────────► Test
          Train ────────► Test

The Agent must never allow future test observations to enter earlier training windows.

Exact window sizes belong in:

configs/wf_config.yaml
28. Data Integrity Failure

If the Agent discovers:

look-ahead bias;
leakage;
incorrect timestamps;
survivorship bias;
corrupted data;
incorrect corporate-action handling;

the affected experiment must be flagged:

DATA_INTEGRITY_FAILURE

The result must not be treated as valid evidence until corrected and rerun.

29. Minimum Dataset Report

Each major experiment should include:

Data Source
Data Version
Universe
Date Range
Frequency
Timezone
Corporate Action Treatment
Missing Data Treatment
Transaction Cost Assumptions
Slippage Assumptions
IS_Train Range
IS_Validate Range
OOS Range
30. Non-Negotiable Rules
RULE 1
No future information may enter a historical decision.

RULE 2
OOS must remain protected until final validation.

RULE 3
Train/validation preprocessing must not contaminate OOS.

RULE 4
Data versions must be identifiable.

RULE 5
Point-in-time availability must be respected where relevant.

RULE 6
Survivorship bias must be addressed when relevant.

RULE 7
Execution assumptions must be explicit.

RULE 8
Data integrity failures invalidate affected results.

RULE 9
OOS results cannot be used to optimize the original strategy.

RULE 10
The exact project split belongs in configs/, not this knowledge file.
31. Relationship With Other Knowledge Files

Strategy discovery rules:

knowledge/autonomous-discovery.md

Strategy evaluation rules:

knowledge/strategy-evaluation.md

Project-wide research rules:

knowledge/quant-protocol.md

Specific dataset dates, windows, and parameters:

configs/
32. Core Principle

A backtest is only as trustworthy as the information boundary that produced it.