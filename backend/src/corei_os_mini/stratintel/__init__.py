"""Strategy intelligence (1.30.0): one strategy case per strategy, from idea to retirement, with gates, research
rigour, regime fitness, live health and edge decay, champion/challenger, a strategy portfolio and decision traces.

Why it exists: strategies were built, tested, approved, run and monitored in separate places with no single record of
where each one stands or whether it still works. This package is the spine that ties the existing parts together.
Must never: place an order, approve a version, or loosen a risk control; every change is audited.
Dependencies: config_store, strategy_registry, trading.*. Consumers: stratintel_api, trading.signals, strategy_registry.
Architectural position: Stage 4 (strategy intelligence) above the existing build, research and run modules.
"""
