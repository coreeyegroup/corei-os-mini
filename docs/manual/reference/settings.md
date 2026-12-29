---
id: ref-settings
title: Reference · Default settings
group: Reference
audience: everyone
order: 4
generated: true
---
# Reference · Default settings

> Written by `scripts/docs_generate.py` from the code on every release. Do not edit by hand: change the code and run the script.

The value each setting has until someone changes it. The page of the manual for each area explains what they do.

## Organisation security (Access › Settings › Security)

| Setting | Default |
|---|---|
| `mfa_mode` | `OFF` |
| `lockout_attempts` | `5` |
| `lockout_minutes` | `15` |
| `password_expiry_days` | `0` |
| `password_reuse` | `0` |
| `idle_minutes` | `0` |
| `max_sessions` | `0` |
| `sign_in_alerts` | `False` |

## Intelligence engine (Intelligence › Settings)

| Setting | Default |
|---|---|
| `enabled` | `True` |
| `interval_seconds` | `60` |
| `timeframes` | `['M1', 'M5', 'M15', 'H1', 'H4', 'D1']` |
| `excluded` | `[]` |
| `version` | `0` |
| `retention_days` | `365` |
| `event_window_minutes` | `30` |

## Risk intelligence (Risk › Settings)

| Setting | Default |
|---|---|
| `mode` | `PROFESSIONAL` |
| `monitor_seconds` | `5` |
| `warn_channels_level` | `80` |
| `projection` | `True` |
| `degraded_state` | `REDUCING` |
| `auto_release_next_day` | `False` |
| `release_needs_second_person_live` | `True` |
| `default_cancel_on_halt` | `RISK_ADDING` |
| `ops_signals` | `{'UNKNOWN_ORDER': 'REDUCING', 'RECON_BREAK': 'REDUCING', 'FEED_FROZEN': 'REDUCING'}` |
| `behaviour` | `{'on': False, 'trades_per_hour': 10, 'losing_streak': 3, 'cooldown_minutes': 30}` |
| `no_trade_windows` | `[]` |
| `square_off` | `[]` |
| `event_block` | `{'on': False, 'before_minutes': 15, 'after_minutes': 15, 'importance': 'HIGH'}` |
| `adaptive_lookback` | `{'short': 20, 'long': 250}` |
| `report_time` | `18:00` |
| `monitor_required` | `True` |
| `degraded_after_seconds` | `60` |
| `approval_timeout_minutes` | `15` |
| `backtest_days` | `250` |
| `india_span` | `{'gate': False}` |
| `correlation_sizing` | `{'on': False, 'strength': '0.5', 'floor': '0.25', 'min_corr': '0.3'}` |
| `monte_carlo` | `{'paths': 5000, 'seed': 7, 'distribution': 'NORMAL', 'df': 5}` |
| `depth` | `{'max_age_seconds': 10, 'participation_pct': 10}` |
| `risk_graphs` | `{'on': True, 'timeframe': 'H1', 'bars': 300, 'on_error': 'REFUSE'}` |

## Strategy intelligence (Strategies › Settings)

| Setting | Default |
|---|---|
| `mode` | `PROFESSIONAL` |
| `thresholds` | `{'RETAIL': {'min_trades': 30, 'min_days': 180, 'robustness_min': 50, 'pbo_max': '0.5', 'dsr_min': None, 'wfe_min': No…` |
| `enforce_live_gates` | `{'RETAIL': False, 'PROFESSIONAL': False, 'INSTITUTIONAL': True}` |
| `regime` | `{'check': {'RETAIL': 'WARN', 'PROFESSIONAL': 'REFUSE', 'INSTITUTIONAL': 'REFUSE'}, 'min_trades_cell': 10, 'trend_thre…` |
| `decay` | `{'window_trades': 30, 'k': 0.5, 'h': 5.0, 'action': {'RETAIL': 'PAUSE', 'PROFESSIONAL': 'NOTIFY', 'INSTITUTIONAL': 'C…` |
| `health` | `{'weights': {'data': 30, 'signals': 20, 'rejects': 20, 'slippage': 15, 'decay': 15}, 'warn_below': 60}` |
| `robustness` | `{'mc_runs': 1000, 'noise_runs': 12, 'noise_spread_mult': '0.5', 'cost_mult': '2', 'sensitivity_pct': 20, 'seed': 11, …` |
| `portfolio` | `{'method': 'EQUAL_RISK', 'max_share_pct': 40, 'corr_cap': '0.7', 'lookback_days': 90}` |
| `challenger` | `{'days': 20}` |
| `revalidate_days` | `30` |
| `traces_keep_days` | `90` |
| `waivers` | `{'modes': ['PROFESSIONAL', 'INSTITUTIONAL'], 'max_days': 30}` |
| `assistant` | `{'RETAIL': True, 'PROFESSIONAL': True, 'INSTITUTIONAL': False}` |
| `compliance` | `{'require_box_type_for_api': True}` |
| `monitor_seconds` | `60` |
| `studio` | `{'view_default': {'RETAIL': 'SIMPLE', 'PROFESSIONAL': 'PRO', 'INSTITUTIONAL': 'PRO'}, 'logic_default': 'RULES', 'opti…` |
| `revalidate_auto` | `True` |
| `recalibrate` | `{'enabled': True, 'min_fills': 30, 'ratio': '1.5'}` |
| `retire_triggers` | `{'regime_extinct_days': 30, 'regime_min_refusals': 10, 'shortfall_days': 30}` |
| `override_max_hours` | `720` |
| `challenger_every_days` | `7` |
| `context` | `{'oc_max_age_minutes': 1440}` |
| `rolls` | `{'auto_paper': True, 'days_before_expiry': 1}` |
| `structures` | `{'auto_entry': True}` |

## Formula proof (Signals › Proof settings)

| Setting | Default |
|---|---|
| `sl_atr` | `1.0` |
| `tp1_atr` | `1.0` |
| `tp2_atr` | `2.0` |
| `partial` | `0.5` |
| `breakeven` | `True` |
| `atr_period` | `14` |
| `horizon` | `{'M5': 48, 'M15': 32, 'M30': 24, 'H1': 24, 'H4': 20, 'D1': 15, 'W1': 10}` |
| `slippage_bps` | `1.0` |
| `commission_bps` | `0.0` |
| `threshold` | `40.0` |
| `buckets` | `[50.0, 70.0, 90.0]` |
| `path` | `['bucket', 'regime', 'vol', 'session']` |
| `event_window_hours` | `2.0` |
| `context_symbols` | `{}` |
| `prior_strength` | `20.0` |
| `folds` | `5` |
| `embargo_bars` | `10` |
| `min_cases` | `30` |
| `t_min` | `3.0` |
| `fdr_q` | `0.1` |
| `ece_max` | `0.05` |
| `stability_min` | `0.6` |
| `retire_after` | `2` |
| `events_kept` | `300` |
| `enabled` | `True` |
| `run_hour_utc` | `22` |
| `timeframes` | `['M15', 'H1', 'H4', 'D1']` |
| `max_instruments` | `10` |
| `instruments` | `[]` |
| `kinds` | `[]` |
| `history_bars` | `0` |
| `live_min` | `20` |
| `live_z_alarm` | `2.5` |
| `brain_statuses` | `['VALIDATED', 'PRODUCTION']` |
| `cluster_corr` | `0.7` |
| `cluster_window` | `500` |
| `min_regime_cases` | `10` |
| `conflict_min_p` | `0.55` |
| `conflict_margin` | `0.06` |
| `weight_cap` | `0.4` |
| `weight_halflife` | `50` |
| `weight_shrink` | `0.5` |
| `take_p` | `0.55` |
| `kelly_fraction` | `0.25` |
| `size_cap` | `1.0` |
| `currency_budget` | `3.0` |
| `top_k` | `[1, 2, 3, 5]` |
| `meta_l2` | `1.0` |
| `meta_min_events` | `30` |
| `entry` | `MARKET` |
| `valid_bars` | `3` |
| `structure_bars` | `20` |
| `sl_min_atr` | `0.5` |
| `sl_max_atr` | `3.0` |
| `grade_overrides` | `{}` |
| `sl_mode` | `LEARNED` |
| `min_plan_r` | `0.0` |
| `max_bar_age` | `2` |
| `order_lifetime` | `PLAN` |
| `valuation_max_age_min` | `60` |
| `valuation_stale` | `WARN` |
| `tp1_stop` | `MOVE` |
| `tp1_stop_basis` | `ENTRY` |

## Server switches (/etc/corei-os-mini/workstation.env)

Read by the server at start. Values are never shown here; the operations runbook explains the ones you change.

- `COREI_AI_KEY`
- `COREI_AI_KEY_FILE`
- `COREI_AI_MODEL`
- `COREI_AI_PROVIDER`
- `COREI_AI_TIMEOUT`
- `COREI_AI_URL`
- `COREI_ALERTS`
- `COREI_BACKUP_DIR`
- `COREI_BACKUP_KEY_FILE`
- `COREI_BROKER_KEY_COMMAND`
- `COREI_BROKER_KEY_FILE`
- `COREI_COLLECTOR_NODE`
- `COREI_DEADMAN_URL`
- `COREI_DISPATCH`
- `COREI_EGRESS_IP`
- `COREI_EXECUTION`
- `COREI_INTEGRATION_WEBHOOKS`
- `COREI_INTEL`
- `COREI_MANUAL_DIR`
- `COREI_MD_ROOT`
- `COREI_MT5_CATALOG_PARSER`
- `COREI_OFFSITE_COMMAND`
- `COREI_OPERATOR_PASSWORD_HASH`
- `COREI_OPERATOR_USER`
- `COREI_PASSWORD_MIN_LENGTH`
- `COREI_PG_DUMP`
- `COREI_PUBLIC_URL`
- `COREI_RESEARCH`
- `COREI_RESEARCH_API_ACCOUNTS`
- `COREI_RESEARCH_API_TOKEN`
- `COREI_RISK`
- `COREI_SMTP_FROM`
- `COREI_SMTP_HOST`
- `COREI_SMTP_PASSWORD`
- `COREI_SMTP_PORT`
- `COREI_SMTP_STARTTLS`
- `COREI_SMTP_USER`
- `COREI_STRATEGY`
- `COREI_TRADING`
- `COREI_TUNNEL_HOST`
- `COREI_TUNNEL_KEYS`
- `COREI_TUNNEL_USER`
- `COREI_UPDATE_ROOT`
- `COREI_UPSTOX_API_BASE`
- `COREI_UPSTOX_INSTRUMENTS_URL`
- `COREI_WEBHOOK_ALLOW_PRIVATE`
