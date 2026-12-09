import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { Run } from '../types';
import { policyLabel } from '../utils';

export function PolicyPanel({ run }: { run: Run }) {
  const { metrics, baseline, plan, planner_diagnostics: diag } = run;
  const data = [
    { name: 'Unmet units', noAction: baseline.unmet_units, plan: metrics.unmet_units },
    { name: 'Expired units', noAction: baseline.expired_units, plan: metrics.expired_units },
    { name: 'Safety shortfall', noAction: baseline.safety_shortfall_unit_days, plan: metrics.safety_shortfall_unit_days },
  ];
  return (
    <section className="panel" aria-labelledby="policy-heading">
      <div className="panelhead">
        <div>
          <h2 id="policy-heading">Policy outcome</h2>
          <p>All figures from the independent FEFO replay engine · {diag?.multiperiod_status ?? 'planner status unavailable'}</p>
        </div>
        <span className="status" aria-label="Selected policy">{policyLabel(diag?.selected_policy, plan.status)}</span>
      </div>
      {diag?.fallback_used && (
        <div className="fallback" role="note"><b>Fallback used.</b> The preferred plan was rejected before selection: {diag.fallback_reason}</div>
      )}
      <div className="chart" role="img" aria-label={`Bar chart: no action versus selected plan. Unmet ${baseline.unmet_units} to ${metrics.unmet_units}, expired ${baseline.expired_units} to ${metrics.expired_units}, safety shortfall ${baseline.safety_shortfall_unit_days} to ${metrics.safety_shortfall_unit_days}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="name" /><YAxis /><Tooltip /><Legend />
            <Bar dataKey="noAction" name="No action" fill="#566474" radius={[5, 5, 0, 0]} />
            <Bar dataKey="plan" name="Selected plan" fill="#0f6b61" radius={[5, 5, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
