import { goto, openDeployment, openStrategyVersion } from './nav';
import { Msg, money, useData, when, type Ctx, type Row } from './StageShell';
import { useRecordField, writeRecordContext } from './workspaceLinks';

export function openWorkflow(strategy: string, version?: string) {
  writeRecordContext('Strategies', 'workflow', { strategy, strategy_version: version });
  goto('Strategies', 'workflow');
}

export function StrategyWorkflow({ ctx }: { ctx: Ctx }) {
  const code = useRecordField('Strategies', 'workflow', 'strategy');
  const linkedVersion = useRecordField('Strategies', 'workflow', 'strategy_version');
  const [registry, registryError] = useData<Row>('config/strategies', 0, [code]);
  const strategy = registry?.items.find((item: Row) => item.code === code);
  const [versions, versionError] = useData<Row>(strategy ? 'config/strategies/' + strategy.id + '/versions' : null, 0);
  const available: Row[] = versions?.items ?? [];
  const version = linkedVersion ? available.find(item => item.id === linkedVersion) : undefined;
  const id = version?.id;
  const [evidence, evidenceError] = useData<Row>(id ? 'trading/strategy-versions/' + id + '/evidence' : null, 30_000);
  const [runs, runError] = useData<Row>(id ? 'trading/backtests?strategy_version_id=' + id : null, 0);
  const [campaigns, campaignError] = useData<Row>(id ? 'trading/research-campaigns?strategy_version_id=' + id : null, 15_000);
  const [deployments, deploymentError] = useData<Row>(id ? 'config/deployments?strategy_version_id=' + id : null, 15_000);
  const scope = strategy?.applies_to ?? [];
  const runnable = strategy?.status === 'ACTIVE' && version?.state !== 'RETIRED';
  const blocked = (evidence?.checks ?? []).filter((item: Row) => item.applies && !item.ok);

  return <section className="intel strategy-workflow" aria-label="Strategy workflow">
    <div className="intel-bar" aria-label="Start strategy work">
      <button className="primary" onClick={() => goto('Strategy Studio', 'flow-start')}>Build in Studio</button>
      <button onClick={() => goto('Strategy Studio', 'scan')}>Scan by instrument</button>
      <button onClick={() => goto('Strategy Studio', 'scan-strategy')}>Scan by strategy</button>
      <button onClick={() => ctx.open('library')}>Strategy library</button>
    </div>
    <div className="intel-bar" aria-label="Strategy workflow selection">
      <label>Strategy <select aria-label="Workflow strategy" value={code} onChange={event => openWorkflow(event.target.value)}>
        <option value="">Select a saved strategy</option>
        {(registry?.items ?? []).map((item: Row) => <option key={item.id} value={item.code}>{item.code} · {item.name}</option>)}
      </select></label>
      <label>Version <select aria-label="Workflow version" value={linkedVersion} disabled={!available.length}
        onChange={event => openWorkflow(code, event.target.value)}>
        <option value="">Select a version</option>
        {available.map(item => <option key={item.id} value={item.id}>v{item.number} · {item.state} · {item.parameters?.timeframe ?? 'H1'}</option>)}
      </select></label>
    </div>
    <Msg error={[registryError, versionError, evidenceError, runError, campaignError, deploymentError].filter(Boolean).join(' · ')} />
    {code && registry && !strategy && <p role="status">This strategy is unavailable.</p>}
    {linkedVersion && versions && !version && <p role="status">This version is unavailable for the selected strategy.</p>}
    {strategy && versions && !available.length && <p>No versions yet. <button onClick={() => openStrategyVersion('review', code, '')}>Open strategy record</button></p>}

    {version && <>
      <header className="strategy-workflow-version">
        <h3>{strategy.name} · v{version.number}</h3>
        <p>{version.state} · {version.parameters?.timeframe ?? 'H1'} · {scope.length ? scope.join(', ') : 'All applicable instruments'}</p>
      </header>
      <ol className="strategy-workflow-stages">
        <li><strong>Test & research</strong>
          <p>{runs ? (runs.items.length ? `${runs.items.length === 100 ? 'Latest 100' : runs.items.length} saved backtests` : 'No saved backtests') : 'Backtest history unavailable until loaded.'}</p>
          <button onClick={() => openStrategyVersion('backtest', code, id)}>Backtest this version</button>
          {runnable && (ctx.canOps || ctx.canRisk) && <button onClick={() => openStrategyVersion('research', code, id)}>Research this version</button>}
          {!!campaigns?.items.length && <details><summary>{campaigns.items.length} linked research campaigns</summary>
            <ul>{campaigns.items.map((campaign: Row) => <li key={campaign.id}>
              <button className="link" onClick={() => openStrategyVersion('research', code, id, undefined, campaign.id)}>
                {campaign.name} · {campaign.status}
              </button></li>)}</ul></details>}
        </li>
        <li><strong>Review evidence</strong>
          <p>{evidence ? (version.state === 'APPROVED' ? 'Version approved' : blocked.length ? `${blocked.length} approval checks unmet` : 'Required evidence checks passed') : 'Evidence unavailable until loaded.'}</p>
          {blocked.length > 0 && version.state === 'DRAFT' && <ul>{blocked.map((item: Row) => <li key={item.code}>{item.found}{item.fix && <> · {item.fix}</>}</li>)}</ul>}
          <button onClick={() => openStrategyVersion('review', code, id)}>Open version evidence</button>
        </li>
        <li><strong>Deploy & monitor</strong>
          <p>{!runnable ? 'This strategy or version is retired.' : version.state !== 'APPROVED' ? 'Approval required before proposing a deployment from this workflow.' :
            evidence?.ok_for_live ? 'Paper evidence checks passed. Live activation follows deployment and risk checks.' : 'Paper deployment is available. Review the evidence for remaining live requirements.'}</p>
          {runnable && version.state === 'APPROVED' && ctx.user.roles?.includes('TRADING_OPS') &&
            <button onClick={() => openStrategyVersion('deploy', strategy.id, id, scope.length === 1 ? scope[0] : undefined, evidence?.backtest?.id)}
              title="Carries the evidence backtest, its instrument and timeframe into the proposal">Propose Paper deployment</button>}
          {deployments?.items.map((item: Row) => <p key={item.id}>
            <button className="link" onClick={() => openDeployment('runtime', { id: item.id, label: item.instrument_symbol })}>
              {item.instrument_symbol} · {item.account_code} · {item.mode === 'PAPER' ? 'Paper' : `Broker ${item.environment}`} · {item.status}
            </button></p>)}
        </li>
      </ol>
      {!!runs?.items.length && <div className="cfg-scroll"><table className="cfg-table compact">
        <caption>Backtests for v{version.number}</caption>
        <thead><tr><th>Run</th><th>Data source</th><th>Trades</th><th>Net P&L</th><th>Drawdown</th><th>Deploy</th></tr></thead>
        <tbody>{runs.items.map((run: Row) => <tr key={run.id}>
          <td><button className="link" onClick={() => openStrategyVersion('backtest', code, id, undefined, run.id)}>{when(run.created_at)}</button></td>
          <td>{run.account_code} · {run.broker_symbol}</td><td>{run.metrics.trades}</td>
          <td>{money(run.metrics.net_pnl, run.metrics.currency)}</td><td>{run.metrics.max_drawdown_pct}%</td>
          <td>{runnable && version.state === 'APPROVED' && ctx.user.roles?.includes('TRADING_OPS')
            ? <button className="link" onClick={() => openStrategyVersion('deploy', strategy.id, id, undefined, run.id)}>From this run</button> : '—'}</td>
        </tr>)}</tbody>
      </table></div>}
    </>}
  </section>;
}
