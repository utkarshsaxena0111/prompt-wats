import { useId, useRef, useState } from 'react';
import { SlidersHorizontal } from 'lucide-react';
import { runWhatIf } from '../api';
import { errorMessage, isAbortError, useRequestGuard } from '../hooks';
import type { Metrics, Plan, WhatIfResult } from '../types';
import { policyLabel } from '../utils';

export function WhatIfPanel({
  scenarioId,
  currentMetrics,
  currentPlan,
  onError,
}: {
  scenarioId: string;
  currentMetrics: Metrics;
  currentPlan: Plan;
  onError: (m: string) => void;
}) {
  const [multiplier, setMultiplier] = useState(1.25);
  const [budget, setBudget] = useState('1000000');
  const [leadDelta, setLeadDelta] = useState(0);
  const [closeRoutes, setCloseRoutes] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<WhatIfResult | null>(null);
  const multId = useId();
  const budgetId = useId();
  const leadId = useId();
  const routesId = useId();
  const begin = useRequestGuard();
  const pending = useRef(false);

  async function simulate() {
    if (pending.current) return;
    pending.current = true;
    const signal = begin();
    setBusy(true);
    onError('');
    try {
      const parsedBudget = budget.trim() === '' ? null : Number(budget);
      if (parsedBudget !== null && (!Number.isFinite(parsedBudget) || parsedBudget < 0)) {
        onError('Enter a finite non-negative budget or leave it blank.');
        return;
      }
      const closed = closeRoutes.split(',').map(x => x.trim()).filter(Boolean);
      const data = await runWhatIf(scenarioId, {
        demand_multiplier: multiplier,
        budget: parsedBudget,
        supplier_lead_time_delta: leadDelta,
        close_routes: closed,
      }, signal);
      if (!signal.aborted) setResult(data);
    } catch (e) {
      if (!signal.aborted && !isAbortError(e)) onError(errorMessage(e, 'What-if simulation failed.'));
    } finally {
      if (!signal.aborted) { pending.current = false; setBusy(false); }
    }
  }

  return (
    <section className="panel" id="what-if" aria-labelledby="whatif-heading">
      <div className="panelhead">
        <div>
          <h2 id="whatif-heading">What-if simulation</h2>
          <p>Isolated counterfactual re-optimization without mutating the active scenario</p>
        </div>
        <SlidersHorizontal aria-hidden="true" />
      </div>
      <form className="whatif-form" onSubmit={e => { e.preventDefault(); void simulate(); }}>
        <label htmlFor={multId}>
          Demand multiplier (0.1–3.0)
          <input
            id={multId}
            type="number"
            min={0.1}
            max={3.0}
            step={0.05}
            value={multiplier}
            onChange={e => setMultiplier(Number(e.target.value))}
          />
        </label>
        <label htmlFor={budgetId}>
          Procurement budget
          <input
            id={budgetId}
            type="number"
            min={0}
            step={50000}
            value={budget}
            onChange={e => setBudget(e.target.value)}
          />
        </label>
        <label htmlFor={leadId}>
          Lead-time shift (days)
          <input
            id={leadId}
            type="number"
            min={-5}
            max={30}
            step={1}
            value={leadDelta}
            onChange={e => setLeadDelta(Number(e.target.value))}
          />
        </label>
        <label htmlFor={routesId}>
          Close routes (e.g. F1-&gt;F2)
          <input
            id={routesId}
            type="text"
            placeholder="F1->F2, F2->F3"
            value={closeRoutes}
            onChange={e => setCloseRoutes(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? 'Simulating…' : 'Run what-if'}
        </button>
      </form>
      <div aria-live="polite">
        {result && (
          <div className="answer">
            <div>
              <strong>Counterfactual policy:</strong>{' '}
              {policyLabel(result.selection.selected_policy, result.plan.status)}
              {result.assumptions.close_routes.length > 0 && ` · Closed routes: ${result.assumptions.close_routes.join(', ')}`}
            </div>
            <div className="tablewrap" tabIndex={0} role="region" aria-label="Original vs counterfactual comparison">
              <table>
                <caption className="sr">Comparison between original scenario plan and what-if counterfactual plan</caption>
                <thead>
                  <tr>
                    <th scope="col">Metric</th>
                    <th scope="col">Original plan</th>
                    <th scope="col">What-if plan</th>
                    <th scope="col">Delta</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Unmet units</td>
                    <td>{currentMetrics.unmet_units}</td>
                    <td>{result.metrics.unmet_units}</td>
                    <td>{result.metrics.unmet_units - currentMetrics.unmet_units}</td>
                  </tr>
                  <tr>
                    <td>Expired units</td>
                    <td>{currentMetrics.expired_units}</td>
                    <td>{result.metrics.expired_units}</td>
                    <td>{result.metrics.expired_units - currentMetrics.expired_units}</td>
                  </tr>
                  <tr>
                    <td>Safety shortfall</td>
                    <td>{currentMetrics.safety_shortfall_unit_days}</td>
                    <td>{result.metrics.safety_shortfall_unit_days}</td>
                    <td>{result.metrics.safety_shortfall_unit_days - currentMetrics.safety_shortfall_unit_days}</td>
                  </tr>
                  <tr>
                    <td>Transfer actions</td>
                    <td>{currentPlan.transfers.length}</td>
                    <td>{result.plan.transfers.length}</td>
                    <td>{result.plan.transfers.length - currentPlan.transfers.length}</td>
                  </tr>
                  <tr>
                    <td>Purchase orders</td>
                    <td>{currentPlan.orders.length}</td>
                    <td>{result.plan.orders.length}</td>
                    <td>{result.plan.orders.length - currentPlan.orders.length}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            {result.selection.fallback_used && result.selection.fallback_reason && (
              <div className="fallback" role="note" style={{ marginTop: 10, marginBottom: 0 }}>
                <b>Fallback used.</b> {result.selection.fallback_reason}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
