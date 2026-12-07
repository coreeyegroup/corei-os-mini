"""Risk intelligence (1.28.0, DEC-177): the loop around the pre-trade gate.

Why it exists: risk was a gate (yes/no at order time) plus reports. This package adds what makes it intelligent:
settings and profile (appetite), budgets, trading states, a continuous monitor with a warning ladder, response
playbooks, plain-language explanations, breach cases, a what-if lab, model validation, analytics and reports.
Purpose: package marker; the modules are settings, scopes, states, explain, monitor, playbooks, profile, cases,
whatif, models, analytics.
Must never: send an order except through trading.oms (which passes the gate); loosen a limit by itself; treat a
missing input as safe.
Dependencies: trading.risk, trading.oms, trading.portfolio, trading.var, config_store. Consumers: trading_api,
risk monitor loop, trading.risk (states and explain in the gate).
Architectural position: Stage 5, around the gate.
"""
