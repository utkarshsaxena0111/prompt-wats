import { useRef, useState } from 'react';
import { Activity, Boxes, MessageSquare, RefreshCw, ShoppingCart, SlidersHorizontal, Truck } from 'lucide-react';
import { ApiError, createScenario, getScenario, rejectTransfer } from './api';
import { errorMessage, isAbortError, useRequestGuard } from './hooks';
import { Assistant } from './components/Assistant';
import { Kpi } from './components/Kpi';
import { PolicyPanel } from './components/PolicyPanel';
import { ForecastTable, InventoryPanel, ProcurementTable, TransfersTable } from './components/Tables';
import { WhatIfPanel } from './components/WhatIfPanel';
import type { Run } from './types';
import { ARCHETYPES } from './utils';

export function App() {
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const mutation = useRef(false);
  const begin = useRequestGuard();
  const active = useRef(0);
  const [generation, setGeneration] = useState(0);

  function advance() {
    active.current += 1;
    setGeneration(active.current);
    setError('');
  }

  const scopedError = (message: string) => {
    if (active.current === generation && !mutation.current) setError(message);
  };
  const [seed, setSeed] = useState(42);
  const [archetype, setArchetype] = useState('mixed');

  async function create() {
    if (mutation.current) return;
    mutation.current = true;
    const signal = begin();
    setBusy(true); setError(''); setNotice('');
    try {
      const next = await createScenario(seed, archetype, signal);
      if (signal.aborted) return;
      advance();
      setRun(next);
    } catch (e) {
      if (!signal.aborted && !isAbortError(e)) setError(errorMessage(e, 'Request failed'));
    } finally {
      if (!signal.aborted) { mutation.current = false; setBusy(false); }
    }
  }

  async function reject(shipmentId: string) {
    if (!run || mutation.current) return;
    mutation.current = true;
    const signal = begin();
    setActionBusy(true); setError(''); setNotice('');
    try {
      const d = await rejectTransfer(run.scenario_id, shipmentId, run.revision, signal);
      if (signal.aborted) return;
      advance();
      setRun({ ...run, revision: d.revision ?? run.revision, plan: d.plan, metrics: d.metrics,
        planner_diagnostics: d.planner_diagnostics ?? { ...run.planner_diagnostics, ...d.selection } });
      setNotice('Transfer rejected and plan re-optimized.');
    } catch (e) {
      if (signal.aborted || isAbortError(e)) return;
      if (e instanceof ApiError && e.status === 409) {
        try {
          const refreshed = await getScenario(run.scenario_id, signal);
          if (signal.aborted) return;
          advance(); setRun(refreshed);
          setNotice('Plan refreshed after a revision conflict. Review the current plan before retrying.');
        } catch (refreshError) {
          if (!signal.aborted && !isAbortError(refreshError)) setError(errorMessage(refreshError, 'Could not refresh plan.'));
        }
      } else setError(errorMessage(e, 'Re-optimization failed.'));
    } finally {
      if (!signal.aborted) { mutation.current = false; setActionBusy(false); }
    }
  }

  return (
    <div className="shell">
      <aside>
        <div className="brand"><div className="logo" aria-hidden="true">M</div><div><b>MedSupply</b><small>INTELLIGENCE</small></div></div>
        <nav aria-label="Sections">
          <a className="active" href="#overview" aria-current="page"><Activity aria-hidden="true" />Overview</a>
          <a href="#inventory"><Boxes aria-hidden="true" />Forecasts & risk</a>
          <a href="#redistribution"><Truck aria-hidden="true" />Redistribution</a>
          <a href="#procurement"><ShoppingCart aria-hidden="true" />Procurement</a>
          <a href="#what-if"><SlidersHorizontal aria-hidden="true" />What-if simulation</a>
          <a href="#assistant"><MessageSquare aria-hidden="true" />Decision assistant</a>
        </nav>
        <div className="sidefoot">DECISION SUPPORT · SIMULATED DATA</div>
      </aside>
      <main id="main">
        <a className="skip" href="#main">Skip to content</a>
        <header id="overview">
          <div><span className="eyebrow">HEALTHCARE SUPPLY CHAIN</span><h1>Operations overview</h1><p>Predict shortages. Protect stock. Coordinate supply.</p></div>
          <div className="actions">
            <label>Scenario seed <input type="number" value={seed} onChange={e => setSeed(Number(e.target.value))} /></label>
            <label>Archetype
              <select value={archetype} onChange={e => setArchetype(e.target.value)}>
                <option value="mixed">Mixed network</option>
                {ARCHETYPES.map(x => <option key={x} value={x}>{x}</option>)}
              </select>
            </label>
            <button onClick={create} disabled={busy || actionBusy}><RefreshCw size={16} aria-hidden="true" />{busy ? 'Running…' : 'Run scenario'}</button>
          </div>
        </header>
        <div role="status">{notice}</div>
        <div aria-live="polite">{error && <div className="error" role="alert">{error}</div>}</div>
        {!run ? (
          <section className="welcome">
            <div className="welcomeicon" aria-hidden="true"><Activity size={28} /></div>
            <h2>Start a supply-chain simulation</h2>
            <p>Generate a reproducible multi-facility scenario, compare no-action against an optimized action plan, and inspect FEFO-replayed outcomes.</p>
            <button onClick={create} disabled={busy || actionBusy}>{busy ? 'Running…' : 'Generate demo scenario'}</button>
          </section>
        ) : (
          <>
            <section className="kpis" aria-label="Key results">
              <Kpi title="Unmet demand" value={run.metrics.unmet_units} sub={`No action: ${run.baseline.unmet_units}`} icon={<Activity />} />
              <Kpi title="Expired units" value={run.metrics.expired_units} sub={`No action: ${run.baseline.expired_units}`} icon={<Boxes />} />
              <Kpi title="Transfer actions" value={run.plan.transfers.length} sub="FEFO replay verified" icon={<Truck />} />
              <Kpi title="Purchase orders" value={run.plan.orders.length} sub={`Planner: ${run.plan.status}`} icon={<ShoppingCart />} />
            </section>
            <PolicyPanel run={run} />
            <section className="two">
              <TransfersTable key={`transfers-${generation}`} transfers={run.plan.transfers} busy={actionBusy || busy} onReject={reject} />
              <ProcurementTable key={`orders-${generation}`} orders={run.plan.orders} />
            </section>
            <ForecastTable key={run.scenario_id} rows={run.forecast_summary} />
            <InventoryPanel key={run.scenario_id} scenarioId={run.scenario_id} onError={scopedError} />
            <WhatIfPanel key={`wi-${generation}`} scenarioId={run.scenario_id} currentMetrics={run.metrics} currentPlan={run.plan} onError={scopedError} />
            <Assistant key={`assistant-${generation}`} scenarioId={run.scenario_id} onError={scopedError} />
          </>
        )}
      </main>
    </div>
  );
}
