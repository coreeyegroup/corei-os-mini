"""Desk plan (split out of workspace_control.py in 1.27.0, CR-30): what a desk configuration implies, and every check.

Why it exists: workspace_control.py had grown to 1,571 lines with four jobs. The plan — input, processing, strategies,
output and readiness checks for a desk, with the size check — is one job and now has its own file. Behaviour is
unchanged; workspace_control.plan() calls this module, so every caller keeps working.
Purpose: plan(db, cfg, desk_id) → {checks, runs, approval, …}; _size_check (its sizing part).
Must never: write anything (it only reads and judges); create, activate or send; hide a FAIL check.
Dependencies: workspace_control (Config, env helpers, health ranks), config_store, oms, decision.ai_status.
Consumers: workspace_control (plan, validate, start, apply), the desk screens through the API.
Architectural position: Stage 6–7 desk orchestration, read side.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException

from .. import config_store as store
from . import oms
from .decision import ai_status
from .workspace_control import ENV_WORDS, HEALTH_FAIL, HEALTH_OK, RANK, Config, env_for, execution_of, mode_of


def plan(db, cfg: Config, desk_id=None) -> dict:
    checks: list[dict] = []

    def check(stage, status, title, detail='', fix='', view=''):
        checks.append({'stage': stage, 'status': status, 'title': title, 'detail': detail, 'fix': fix, 'view': view})

    env = cfg.output.environment   # the highest chosen; envs: all of them
    envs = cfg.output.environments
    mode = mode_of(env)
    from .. import platform_mode
    operating = platform_mode.get(db)['operating']
    # 0.74.0: the approval rule that actually applies (the server's own _four_eyes), not a fixed sentence.
    approval = {'operating': operating, 'live_start': 'SELF' if operating == 'SOLO' else 'SECOND_PERSON',
                'source': 'Setup › Platform mode', 'live_orders': 'the LIVE four-eyes order policy (Risk › Limits)'}
    src_ids = [str(s) for s in cfg.input.sources]
    pins = {str(k): str(v) for k, v in cfg.input.pins.items()}
    sources = {str(r['id']): dict(r) for r in db.execute('SELECT id, code, name, status, purpose FROM cfg_connections WHERE id = ANY(%s)',
                                                          (list(dict.fromkeys(src_ids + list(pins.values()))),)).fetchall()}
    pin_ok = {c for c in set(pins.values()) if c in sources and sources[c]['status'] == 'ACTIVE' and sources[c]['purpose'] != 'TRADING'}
    usable_src = [s for s in src_ids if s in sources and sources[s]['status'] == 'ACTIVE' and sources[s]['purpose'] != 'TRADING']
    bad_src = [sources[s]['code'] if s in sources else s for s in src_ids if s not in usable_src]
    if not src_ids and not pins:
        check('Input', 'FAIL', 'Choose at least one data source', 'Without a data source no run has prices or bars.',
              'Add a source under Input → Data sources.', 'Market data')
    elif not usable_src and not pin_ok:
        check('Input', 'FAIL', 'No usable data source', f"Inactive or trading-only: {', '.join(bad_src)}.",
              'Activate the connection in Setup, or choose another source.', 'Configuration')
    elif usable_src:
        check('Input', 'WARN' if bad_src else 'PASS', f"Sources · {', '.join(sources[s]['code'] for s in usable_src)}",
              f"Left out (inactive or trading-only): {', '.join(bad_src)}." if bad_src else 'First source is primary; the others are backups for instruments it does not carry.')

    ins_ids = [str(i) for i in cfg.input.instruments]
    instruments = {str(r['id']): dict(r) for r in db.execute('SELECT id, symbol, status FROM cfg_instruments WHERE id = ANY(%s)',
                                                              (ins_ids,)).fetchall()}
    mappings: dict[str, dict] = {}
    for m in db.execute("""SELECT id, connection_id, instrument_id, broker_symbol FROM cfg_symbol_mappings
                           WHERE instrument_id = ANY(%s) AND connection_id = ANY(%s) AND usage IN ('MARKET_DATA','BOTH') AND status='ACTIVE'""",
                        (ins_ids, list(set(usable_src) | pin_ok))).fetchall():
        mappings.setdefault(str(m['instrument_id']), {})[str(m['connection_id'])] = dict(m)
    data: dict[str, dict] = {}
    no_map, inactive, pinned_bad = [], [], []
    for i in ins_ids:
        if i not in instruments or instruments[i]['status'] != 'ACTIVE':
            inactive.append(instruments.get(i, {}).get('symbol', i))
            continue
        if i in pins:   # 0.82.0: pinned to one connection, no fall-back
            found = mappings.get(i, {}).get(pins[i]) if pins[i] in pin_ok else None
            if not found:
                pc = sources.get(pins[i], {}).get('code', pins[i])
                pinned_bad.append(f"{instruments[i]['symbol']} → {pc}" + ('' if pins[i] in pin_ok else ' (inactive or trading-only)'))
        else:
            found = next((mappings[i][s] for s in usable_src if s in mappings.get(i, {})), None)
        if found:
            data[i] = found
        elif i not in pins:
            no_map.append(instruments[i]['symbol'])
    if pinned_bad:
        check('Input', 'WARN', f'{len(pinned_bad)} pinned instrument(s) have no price on their pinned source', '; '.join(pinned_bad[:8]),
              'Map the symbol on that connection in Setup → Symbols, or pin another source (Input → Instruments → source).', 'Configuration')
    if pins and data:
        n = sum(1 for i in data if i in pins)
        if n:
            check('Input', 'PASS', f'{n} instrument(s) pinned to a source', '; '.join(f"{instruments[i]['symbol']} → {sources[pins[i]]['code']}" for i in data if i in pins)[:400])
    if not ins_ids:
        check('Input', 'FAIL', 'Choose at least one instrument', fix='Add instruments under Input → Instruments.')
    elif not data:
        check('Input', 'FAIL', 'No instrument has a price source', f"No market-data symbol on the chosen sources for: {', '.join(no_map + inactive)}.",
              'Map the instrument on a source connection in Setup → Symbols, or add a source that carries it.', 'Configuration')
    else:
        left = no_map + inactive
        check('Input', 'WARN' if left else 'PASS', f'Instruments · {len(data)} of {len(ins_ids)} have a price source',
              (f"Left out: {', '.join(no_map)} (no market-data symbol on these sources)" if no_map else '')
              + (f"{'; ' if no_map else ''}inactive: {', '.join(inactive)}" if inactive else ''),
              'Map the missing symbols in Setup → Symbols.' if left else '', 'Configuration' if left else '')

    # Market data health, per instrument on its chosen source (Stage 1 plan health).
    if data:
        plans = db.execute("""SELECT p.instrument_id, a.connection_id, p.code, p.status, h.state, h.detail
                              FROM md_collection_plans p JOIN cfg_accounts a ON a.id=p.account_id
                              LEFT JOIN md_plan_health h ON h.plan_id=p.id
                              WHERE p.instrument_id = ANY(%s) AND p.status <> 'ARCHIVED'""", (list(data),)).fetchall()
        failing, waiting, missing = [], [], []
        for i, m in data.items():
            mine = [p for p in plans if str(p['instrument_id']) == i and str(p['connection_id']) == str(m['connection_id'])]
            sym = instruments[i]['symbol']
            if any(p['status'] == 'ACTIVE' and p['state'] in HEALTH_OK for p in mine):
                continue
            bad = [p for p in mine if p['state'] in HEALTH_FAIL]
            if bad:
                failing.append(f"{sym} ({bad[0]['code']}: {bad[0]['detail'] or bad[0]['state'].lower().replace('_', ' ')})")
            elif mine:
                waiting.append(f"{sym} ({(mine[0]['state'] or mine[0]['status']).lower().replace('_', ' ')})")
            else:
                missing.append(sym)
        if failing:
            check('Market data', 'FAIL', 'A collection plan can never receive a price', '; '.join(failing),
                  'Fix the symbol or the error in Market data, or remove the instrument here.', 'Market data')
        if waiting or missing:
            check('Market data', 'WARN', 'Some instruments have no live feed yet',
                  '; '.join(([f"No collection plan: {', '.join(missing)}"] if missing else []) + ([f"Not live: {', '.join(waiting)}"] if waiting else [])),
                  'Create or start a collection plan in Market data; runs evaluate only on bars that arrive.', 'Market data')
        if not (failing or waiting or missing):
            check('Market data', 'PASS', 'Every instrument has a live (or closed-market) feed')

    # Strategies: approved versions; in Observe also a draft (0.72.0 shadow: its decisions are recorded, never ordered).
    # The timeframe must be one of the desk's.
    strat_ids = [str(p.strategy_id) for p in cfg.processing.strategies]
    strategies = {str(r['id']): dict(r) for r in db.execute('SELECT id, code, status, applies_to FROM cfg_strategies WHERE id = ANY(%s)',
                                                             (strat_ids,)).fetchall()}
    versions = {str(r['id']): dict(r) for r in db.execute(
        """SELECT id, strategy_id, number, state, parameters->>'timeframe' AS timeframe FROM cfg_strategy_versions WHERE strategy_id = ANY(%s)""",
        (strat_ids,)).fetchall()}
    chosen: dict[str, dict] = {}
    out_strats = []
    for p in cfg.processing.strategies:
        sid = str(p.strategy_id)
        s = strategies.get(sid)
        if not s or s['status'] != 'ACTIVE':
            out_strats.append(f"{s['code'] if s else sid}: retired")
            continue
        mine = [v for v in versions.values() if str(v['strategy_id']) == sid]
        latest = (lambda state: max((x for x in mine if x['state'] == state), key=lambda x: x['number'], default=None))
        v = versions.get(str(p.version_id)) if p.version_id else latest('APPROVED') or (latest('DRAFT') if env == 'OBSERVE' else None)
        if not v or str(v['strategy_id']) != sid:
            out_strats.append(f"{s['code']}: no approved version" + (' (Observe can run its draft as a shadow)' if latest('DRAFT') else ''))
            continue
        if v['state'] != 'APPROVED' and not (env == 'OBSERVE' and v['state'] == 'DRAFT'):
            out_strats.append(f"{s['code']} v{v['number']}: {v['state'].lower()}, not approved"
                              + (' (Observe can run it as a shadow; approve it in the Strategy pipeline below)' if v['state'] == 'DRAFT' else ''))
            continue
        tf = v['timeframe'] or 'H1'
        if cfg.input.timeframes and tf not in cfg.input.timeframes:
            out_strats.append(f"{s['code']} v{v['number']}: runs on {tf}, not one of this workspace's timeframes")
            continue
        chosen[sid] = {**v, 'code': s['code'], 'timeframe': tf, 'applies_to': s.get('applies_to'),
                       'confirm': [t for t in p.confirm if t != tf]}
    if not strat_ids:
        check('Processing', 'FAIL', 'Choose at least one strategy', fix='Add strategies under Processing → Strategies.', view='Strategies')
    elif not chosen:
        check('Processing', 'FAIL', 'No strategy can run', '; '.join(out_strats),
              'Backtest and approve it in the Strategy pipeline below (or run it in Observe first), or add its timeframe under Input → Timeframes.',
              'Strategies')
    else:
        shadows = [f"{v['code']} v{v['number']}" for v in chosen.values() if v['state'] == 'DRAFT']
        check('Processing', 'WARN' if out_strats else 'PASS', f'Strategies · {len(chosen)} of {len(strat_ids)} in scope'
              + (f' · {len(shadows)} shadow' if shadows else ''),
              '; '.join((['Left out: ' + '; '.join(out_strats)] if out_strats else [])
                        + ([f"Shadow (draft, decisions recorded, never ordered): {', '.join(shadows)}"] if shadows else []))
              or ('Each strategy runs on its approved version\'s own timeframe.'
                  + ''.join(f" {v['code']}: {v['timeframe']}, confirmed on {', '.join(v['confirm'])}." for v in chosen.values() if v['confirm'])),
              'Backtest and approve it in the Strategy pipeline below, or add its timeframe.' if out_strats else '', 'Strategies' if out_strats else '')

    # 0.82.0 decision: the engine recipe must be valid; an AI role that can hold needs the analyst configured on the server.
    dc = cfg.processing.decision
    if dc.route != 'STRATEGY' or dc.ai.role != 'OFF':
        from . import execution_intel
        try:
            execution_intel.check_formula(dc.engine)
            words = {'STRATEGY': 'strategy signals go on; the engine and AI are recorded only',
                     'ENGINE_CONFIRM': 'a strategy entry needs the engine on the same side',
                     'ENGINE_AND_AI': 'a strategy entry needs the engine and the AI analyst on the same side'}[dc.route]
            ins_used = len(dc.engine.signals) + len(dc.engine.library_signals) + len(dc.engine.strategies) + len(dc.engine.library_strategies)
            check('Processing', 'PASS', f"Decision · {dc.route.replace('_', ' ').lower()} · AI {dc.ai.role.lower()}",
                  f"{words}. Engine: {dc.engine.method.lower()}, |score| ≥ {dc.engine.min_score}, market"
                  f"{' + higher timeframes' if dc.engine.use_htf else ''} + {ins_used} signal / strategy input(s). Exits always pass.")
        except HTTPException as e:
            check('Processing', 'FAIL', 'Decision engine formula is invalid', str(e.detail), 'Fix the formula under Processing → Decision engine.')
        st = ai_status()
        needs_ai = dc.route == 'ENGINE_AND_AI' or dc.ai.role in ('CONFIRM', 'VETO')
        if (needs_ai or dc.ai.role == 'ADVISE') and not st['configured']:
            check('Processing', 'FAIL' if needs_ai and dc.ai.on_failure == 'HOLD' else 'WARN', 'AI analyst is not configured on the server',
                  st['why'] + ('. Every entry would be held (the desk holds on failure).' if needs_ai and dc.ai.on_failure == 'HOLD' else '. Entries go on without it.'),
                  'The server owner sets COREI_AI_PROVIDER, COREI_AI_MODEL and COREI_AI_KEY_FILE, or choose AI: off.')

    # Accounts: environment must match; order sending must be on for DEMO / LIVE (read only — never switched here).
    acc_ids = [str(a) for a in cfg.output.accounts]
    accounts = {str(r['id']): dict(r) for r in db.execute(
        """SELECT a.id, a.code, a.status, a.trading_permission, a.connection_id, c.environment, c.purpose
           FROM cfg_accounts a JOIN cfg_connections c ON c.id=a.connection_id WHERE a.id = ANY(%s)""", (acc_ids,)).fetchall()}
    usable_acc, bad_acc, acc_env = [], [], {}
    for a in acc_ids:
        r = accounts.get(a)
        e = env_for(envs, r['environment']) if r else None
        why = ('not found' if not r else 'market-data-only connection' if r['purpose'] == 'MARKET_DATA' else 'inactive' if r['status'] != 'ACTIVE'
               else f"a {r['environment']} account" if e is None else '')
        if e in ('DEMO', 'LIVE') and r and not why and r['trading_permission'] == 'DISABLED':
            why = 'trading permission disabled'
        if why:
            bad_acc.append(f"{r['code'] if r else a}: {why}")
        else:
            usable_acc.append(a)
            acc_env[a] = e
    used_envs = sorted(set(acc_env.values()), key=RANK.get)
    if not acc_ids:
        check('Output', 'FAIL', 'Choose at least one account',
              'Every run is booked to an account' + (' (Observe and Paper send nothing to it).' if mode == 'PAPER' else '.'),
              'Add an account under Output → Accounts.')
    elif not usable_acc:
        check('Output', 'FAIL', f"No account can be used for {' / '.join(e.title() for e in envs)}", '; '.join(bad_acc),
              'Choose an account of the right environment, or change the environment.', 'Configuration')
    else:
        check('Output', 'WARN' if bad_acc else 'PASS', f"Accounts · {', '.join(accounts[a]['code'] for a in usable_acc)}",
              ('Left out: ' + '; '.join(bad_acc)) if bad_acc else
              (ENV_WORDS[used_envs[0]] if len(used_envs) == 1 else
               ' '.join(f"{ENV_WORDS[e]} ({', '.join(accounts[a]['code'] for a in usable_acc if acc_env[a] == e)})" for e in used_envs)))
    controls = store.execution_controls(db)
    for be in (e for e in used_envs if e in ('DEMO', 'LIVE')):
        if not controls.get(be, {}).get('trading_enabled'):
            check('Output', 'FAIL', f'{be} order sending is off',
                  'LIVE order sending is an owner control; a workspace never turns it on.' if be == 'LIVE' else 'DEMO order sending is off in Controls.',
                  'An authorised owner switches it on in Setup → Controls, or choose Observe or Paper.', 'Configuration')
    if usable_acc and data and chosen:
        from . import setup_gates
        for ge in dict.fromkeys('PAPER' if mode_of(e) == 'PAPER' else e for e in used_envs):   # one gate run per environment
            tag = f" · {ge.title()}" if len(used_envs) > 1 else ''
            gates = setup_gates.check(db, ge, accounts=[a for a in usable_acc if (mode_of(acc_env[a]) == 'PAPER') == (ge == 'PAPER')
                                                        and (ge == 'PAPER' or acc_env[a] == ge)], instruments=list(data),
                                      strategies=[sid for sid, v in chosen.items() if v['state'] == 'APPROVED'])   # a shadow draft orders nothing
            for b in gates['blocking']:
                check('Setup', 'FAIL', f"Setup gate: {b['name']} ({b['level'].lower()}){tag}", '; '.join(i['text'] for i in b['items'][:4]),
                      b['items'][0]['fix'] + (' Or ask for an override in Setup.' if b['level'] != 'HARD' else ' This gate is hard: no override.'), 'Setup')
            for w in gates['warnings']:
                check('Setup', 'WARN', f"Setup gate: {w['name']}{tag}", '; '.join(i['text'] for i in w['items'][:4]), w['items'][0]['fix'], 'Setup')
            for o in gates['overridden']:
                check('Setup', 'WARN', f"Setup gate: {o['name']} overridden until {str(o['until'])[:16]}{tag}",
                      '; '.join(i['text'] for i in o['items'][:4]))
    if 'LIVE' in used_envs:
        from . import readiness
        live = readiness.live_policy(db)
        if not live['ok']:
            check('Risk', 'FAIL', 'The pre-LIVE policy is not met', '; '.join(u['detail'] for u in live['unmet']),
                  'Meet each rule (Risk › Limits, Execution, Setup › Users and Alerts) or record an exception where allowed.', 'Risk')
        from . import governance
        # 1.25.0 (G-04): the same per-instrument, per-timeframe evidence as activating one deployment on LIVE.
        from ..strategy_registry import applicable
        gaps = list(dict.fromkeys(g for v in chosen.values() for i in data
                                  if applicable(v.get('applies_to'), instruments[i]['symbol'])
                                  for g in [governance.live_evidence_gap(db, v['id'], i, v['timeframe'])] if g))
        if gaps:
            check('Processing', 'FAIL', 'Strategies without LIVE evidence', '; '.join(gaps),
                  'Run them on Paper until the paper record is met (Strategies › Evidence).', 'Strategies')
        if approval['live_start'] == 'SELF':
            check('Output', 'PASS', 'LIVE start · SOLO operating mode',
                  'You may start it yourself (Setup › Platform mode is SOLO); every LIVE order still follows the LIVE order policy.')
        else:
            check('Output', 'WARN', 'LIVE needs a second person',
                  'TEAM operating mode: a different person must start this workspace than the one who last changed its settings; '
                  'every LIVE order also follows the LIVE four-eyes policy.')

    # Risk: limits are inherited from the risk stage and can never be loosened here.
    limits = db.execute('SELECT kind, scope, target_id FROM risk_limits WHERE enabled').fetchall()
    kills = db.execute("SELECT scope, target_id, reason FROM risk_kill_switches WHERE engaged").fetchall()
    if any(k['scope'] == 'FIRM' for k in kills):
        check('Risk', 'WARN', 'The firm-wide kill switch is engaged', 'Runs start, but every order is refused until it is released.', view='Risk')
    if mode == 'BROKER' and not limits:
        check('Risk', 'WARN', 'No risk limits are set', 'Every order still passes the risk check, but nothing caps size or loss.',
              'Set limits in Risk (daily loss, position size).', 'Risk')
    else:
        check('Risk', 'PASS', f'Risk · {len(limits)} limit(s) apply',
              'Inherited from Risk; a workspace can never loosen them. Every order passes the pre-trade check.')
    if env != 'OBSERVE':   # 0.72.0 readiness: what else stands between a decision and an order (Observe orders nothing)
        covered = {str(x['target_id']) for x in limits if x['scope'] == 'ACCOUNT'}
        bare = [accounts[a]['code'] for a in usable_acc if a not in covered]
        if bare and not any(x['scope'] == 'FIRM' for x in limits) and not (mode == 'BROKER' and not limits):   # that case warned above
            check('Risk', 'WARN', 'Accounts without a risk limit', f"No firm or account limit covers: {', '.join(bare)}.",
                  'Set limits for them in Risk › Limits (or a firm-wide limit).', 'Risk')
        if not db.execute("SELECT 1 FROM cfg_alert_channels WHERE status='ACTIVE' LIMIT 1").fetchone():
            check('Risk', 'WARN', 'No alert channel', 'Kill switches, rejected orders and unknown order outcomes alert nobody.',
                  'Add an e-mail, Telegram or webhook channel in Settings › Alerts.', 'Settings')

    # The runs: strategy × instrument × account, one deployment per combination.
    runs: list[dict] = []
    if chosen and data and usable_acc:
        trading = {(str(r['connection_id']), str(r['instrument_id'])) for r in db.execute(
            """SELECT connection_id, instrument_id FROM cfg_symbol_mappings WHERE usage IN ('TRADING','BOTH') AND status='ACTIVE'
               AND instrument_id = ANY(%s)""", (list(data),)).fetchall()}
        existing = {(str(r['strategy_id']), str(r['instrument_id']), str(r['account_id'])): dict(r) for r in db.execute(
            """SELECT d.id, d.strategy_id, d.instrument_id, d.account_id, d.status, d.mode, d.strategy_version_id,
                      w.id AS desk_id, w.name AS desk_name, r.role,
                      EXISTS (SELECT 1 FROM pf_positions p WHERE p.deployment_id=d.id AND p.mode='BROKER' AND p.quantity <> 0) AS broker_open,
                      EXISTS (SELECT 1 FROM oms_orders o WHERE o.deployment_id=d.id AND o.mode='BROKER' AND o.state = ANY(%s)) AS broker_orders
               FROM cfg_deployments d LEFT JOIN ws_runs r ON r.deployment_id=d.id AND r.role IN ('OWNED','ADOPTED')
               LEFT JOIN ws_workspaces w ON w.id=r.workspace_id
               WHERE d.strategy_id = ANY(%s) AND d.instrument_id = ANY(%s) AND d.account_id = ANY(%s)
                 AND d.timeframe IS NULL   -- 1.19.0: a desk runs the version's own timeframe; overrides are separate runs""",
            (list(oms.OPEN), list(chosen), list(data), usable_acc)).fetchall()}
        no_trade, not_applicable = [], []
        for sid, v in chosen.items():
            for i, m in data.items():
                if v.get('applies_to') and instruments[i]['symbol'] not in v['applies_to']:   # 0.75.0: enforced applicability
                    not_applicable.append(f"{v['code']} × {instruments[i]['symbol']}")
                    continue
                for a in usable_acc:
                    renv = acc_env[a]
                    rmode = mode_of(renv)
                    base = {'strategy_id': sid, 'strategy_code': v['code'], 'version_id': str(v['id']), 'version_number': v['number'], 'version_state': v['state'],
                            'timeframe': v['timeframe'], 'confirm': v['confirm'], 'instrument_id': i, 'symbol': instruments[i]['symbol'], 'account_id': a,
                            'account_code': accounts[a]['code'], 'data_mapping_id': str(m['id']), 'data_symbol': m['broker_symbol'],
                            'environment': renv, 'mode': rmode}
                    if rmode == 'BROKER' and (str(accounts[a]['connection_id']), i) not in trading:
                        no_trade.append(f"{instruments[i]['symbol']} on {accounts[a]['code']}")
                        continue
                    e = existing.get((sid, i, a))
                    if not e:
                        runs.append({**base, 'action': 'CREATE', 'reason': 'New run owned by this workspace'})
                    elif e['status'] == 'ENDED':
                        runs.append({**base, 'action': 'SKIP', 'deployment_id': str(e['id']),
                                     'reason': 'An ended deployment holds this combination; delete it in Strategies to run it here'})
                    elif e['desk_id'] and str(e['desk_id']) == str(desk_id):
                        runs.append({**base, 'action': 'KEEP', 'deployment_id': str(e['id']), 'status': e['status'], 'role': e['role'],
                                     'reason': 'Already run by this workspace'})
                    elif e['desk_id']:
                        runs.append({**base, 'action': 'WATCH', 'deployment_id': str(e['id']), 'controlled_by': e['desk_name'],
                                     'reason': f"Runs in “{e['desk_name']}”: only one workspace may control it; watched here"})
                    elif e['mode'] != rmode and e['mode'] == 'BROKER' and (e['broker_open'] or e['broker_orders']):
                        runs.append({**base, 'action': 'WATCH', 'deployment_id': str(e['id']),
                                     'reason': 'An existing broker deployment with an open broker position or working order: close them '
                                               'before it can move to paper; watched here'})
                    elif e['mode'] != rmode:
                        target = {'PAPER': 'paper', 'BROKER': f"broker {renv}"}[rmode]
                        runs.append({**base, 'action': 'ADOPT', 'deployment_id': str(e['id']), 'status': e['status'],
                                     'switch_mode': True, 'from_mode': e['mode'],
                                     'reason': f"An existing {e['mode'].lower()} deployment outside any workspace: adopt it and move it to "
                                               f"{target} to run it here (asked at Start), or leave it watched"})
                    else:
                        runs.append({**base, 'action': 'ADOPT', 'deployment_id': str(e['id']), 'status': e['status'],
                                     'reason': f"An existing {e['status'].lower()} deployment outside any workspace: adopt it to control it here, or watch it"})
        if no_trade:
            check('Output', 'WARN', 'Some instruments cannot be traded on some accounts',
                  'No trading symbol on the account connection: ' + ', '.join(no_trade[:12]) + (' …' if len(no_trade) > 12 else ''),
                  'Map the trading symbol in Setup → Symbols.', 'Configuration')
        if not_applicable:
            check('Processing', 'WARN', f'{len(not_applicable)} strategy × instrument pair(s) left out: not applicable',
                  '; '.join(not_applicable[:8]) + ('…' if len(not_applicable) > 8 else ''),
                  "The strategy is limited to other instruments (Setup › Strategies › Runs only on).", 'Strategies')
        _size_check(db, cfg, runs, instruments, accounts, check)
        watched = [r for r in runs if r['action'] == 'WATCH' and r.get('controlled_by')]
        if watched:
            check('Ownership', 'WARN', f'{len(watched)} run(s) are controlled by another workspace',
                  '; '.join(f"{r['strategy_code']} × {r['symbol']} × {r['account_code']} in “{r['controlled_by']}”" for r in watched[:6]),
                  'They are watched here. Stop them there, or remove them from that workspace, to run them here.')
        adoptable = [r for r in runs if r['action'] == 'ADOPT']
        if adoptable:
            moving = [r for r in adoptable if r.get('switch_mode')]
            check('Ownership', 'WARN', f'{len(adoptable)} existing deployment(s) can be adopted',
                  'Start asks you to confirm each one; unconfirmed ones are watched, not changed.'
                  + (f" {len(moving)} of them run in another mode ({', '.join(sorted({r['from_mode'].lower() for r in moving}))}); adopting moves "
                     f"them to {'paper' if mode == 'PAPER' else 'broker ' + env}." if moving else ''),
                  'Tick them in the Start window to run them from this workspace.')
        if not watched and not adoptable:
            check('Ownership', 'PASS', 'No other workspace controls these runs')
    if env != 'OBSERVE':
        in_scope = {'ACCOUNT': {a: accounts[a]['code'] for a in usable_acc}, 'INSTRUMENT': {i: instruments[i]['symbol'] for i in data},
                    'STRATEGY': {sid: v['code'] for sid, v in chosen.items()},
                    'DEPLOYMENT': {r['deployment_id']: f"{r['strategy_code']} × {r['symbol']} × {r['account_code']}" for r in runs if r.get('deployment_id')}}
        held = [f"{k['scope'].lower()} {in_scope[k['scope']][str(k['target_id'])]}: {k['reason']}" for k in kills
                if k['scope'] != 'FIRM' and str(k['target_id']) in in_scope.get(k['scope'], {})]
        if held:
            check('Risk', 'WARN', f'{len(held)} kill switch(es) hold orders here', '; '.join(held[:6]),
                  'Fix the cause, then release it with a reason in Risk › Kill switches.', 'Risk')
    controllable = [r for r in runs if r['action'] in ('CREATE', 'KEEP', 'ADOPT')]
    if chosen and data and usable_acc and not controllable:
        why = '; '.join(f"{r['strategy_code']} × {r['symbol']} × {r['account_code']}: {r['reason']}" for r in runs[:6]) \
            or 'No instrument can be traded on these accounts (no trading symbol).'
        check('Ownership', 'FAIL', 'Nothing to run', why,
              'Stop it in the workspace that controls it, delete an ended deployment in Strategies, or map the trading symbol.', 'Strategies')
    order = {'FAIL': 0, 'WARN': 1, 'PASS': 2}
    checks.sort(key=lambda c: (['Setup', 'Input', 'Market data', 'Processing', 'Risk', 'Output', 'Ownership'].index(c['stage']), order[c['status']]))
    return {
        'checks': checks, 'runs': runs, 'approval': approval, 'ready': not any(c['status'] == 'FAIL' for c in checks) and bool(controllable),
        'environment': env, 'environments': envs, 'account_environments': {a: acc_env[a] for a in usable_acc},
        'mode': mode, 'handoff': execution_of(cfg.output)['handoff'],
        'feeds': {i: {'symbol': instruments[i]['symbol'], 'mapping_id': str(m['id']), 'connection_id': str(m['connection_id']),
                      'connection': sources.get(str(m['connection_id']), {}).get('code'),
                      'connection_name': sources.get(str(m['connection_id']), {}).get('name'), 'broker_symbol': m['broker_symbol'], 'pinned': i in pins}
                  for i, m in data.items()},
        'coverage': {'instruments': [len(data), len(ins_ids)], 'strategies': [len(chosen), len(strat_ids)],
                     'accounts': [len(usable_acc), len(acc_ids)], 'timeframes': sorted({v['timeframe'] for v in chosen.values()}),
                     'create': sum(r['action'] == 'CREATE' for r in runs), 'keep': sum(r['action'] == 'KEEP' for r in runs),
                     'adopt': sum(r['action'] == 'ADOPT' for r in runs), 'watch': sum(r['action'] == 'WATCH' for r in runs),
                     'skip': sum(r['action'] == 'SKIP' for r in runs)},
        'checked_at': datetime.now(timezone.utc).isoformat(),
    }


def _size_check(db, cfg: Config, runs: list[dict], instruments: dict, accounts: dict, check) -> None:
    """A fixed size that every order would breach is a configuration error, not a market event: say so before Start."""
    from .common import D, fx_rate, quote
    from .risk import applicable
    sz = cfg.processing.sizing
    if sz.method != 'FIXED_QTY' or not sz.quantity:
        return
    qty = D(sz.quantity)
    seen, refused, notes = set(), [], []
    for r in runs:
        if r['action'] not in ('CREATE', 'KEEP', 'ADOPT') or (r['instrument_id'], r['account_id']) in seen:
            continue
        seen.add((r['instrument_id'], r['account_id']))
        lim = applicable(db, {'ACCOUNT': r['account_id'], 'INSTRUMENT': r['instrument_id'], 'STRATEGY': r['strategy_id']})
        ins = db.execute('SELECT symbol, contract_size, quote_currency FROM cfg_instruments WHERE id=%s', (r['instrument_id'],)).fetchone()
        if 'MAX_ORDER_QTY' in lim and qty > D(lim['MAX_ORDER_QTY']['value']):
            refused.append(f"{ins['symbol']} on {r['account_code']}: {qty.normalize()} lots > order limit {D(lim['MAX_ORDER_QTY']['value']).normalize()}")
        q = quote(db, r['account_id'], r['instrument_id'])
        if q and q.get('mid'):
            ccy = db.execute('SELECT base_currency FROM cfg_accounts WHERE id=%s', (r['account_id'],)).fetchone()['base_currency'] or 'USD'
            rate = fx_rate(db, ins['quote_currency'], ccy)
            if rate is not None:
                value = (qty * (D(ins['contract_size']) or 1) * q['mid'] * rate).quantize(D('0.01'))
                notes.append(f"{ins['symbol']}: {qty.normalize()} lots ≈ {value.normalize()} {ccy}")
                if 'MAX_ORDER_NOTIONAL' in lim and value > D(lim['MAX_ORDER_NOTIONAL']['value']):
                    refused.append(f"{ins['symbol']} on {r['account_code']}: order value {value.normalize()} {ccy} > limit "
                                   f"{D(lim['MAX_ORDER_NOTIONAL']['value']).normalize()} {ccy}")
    if refused:
        check('Risk', 'FAIL', 'Every order would be refused by a risk limit', '; '.join(refused),
              'Reduce the quantity under Processing → Sizing, or use Risk % of equity sizing.')
    elif notes:
        check('Risk', 'PASS', 'Order size fits the limits', '; '.join(notes[:6]))
