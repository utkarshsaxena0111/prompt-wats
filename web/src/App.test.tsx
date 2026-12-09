import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from './App';
import { policyLabel, percent } from './utils';
import type { Run } from './types';

class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;

const metrics = { unmet_units: 5, expired_units: 2, safety_shortfall_unit_days: 9 };
const base = { unmet_units: 50, expired_units: 20, safety_shortfall_unit_days: 90 };
const run = (over: Partial<Run> = {}): Run => ({
  scenario_id: 's1', metrics, baseline: base,
  plan: { status: 'multiperiod_optimal', orders: [], transfers: [{ shipment_id: 'T1', batch_id: 'B1', medicine_id: 'M1', source_facility_id: 'F1', destination_facility_id: 'F2', quantity: 7, dispatch_day: 1, transit_days: 2 }] },
  forecast_summary: [{ facility_id: 'F1', medicine_id: 'M1', pattern: 'smooth', model: 'ses', forecast_total: 120.4, stockout_risk_30d: 0.256 }],
  planner_diagnostics: { multiperiod_status: 'multiperiod_optimal', selected_policy: 'multiperiod_milp', fallback_used: false, fallback_reason: null },
  ...over,
});
const respond = (body: unknown, ok = true, status = 200) =>
  vi.fn().mockResolvedValue({ ok, status, statusText: 'err', json: async () => body });

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('utils', () => {
  it('maps policy ids to labels with fallback', () => {
    expect(policyLabel('greedy', 'x')).toBe('Greedy heuristic');
    expect(policyLabel(undefined, 'multiperiod_optimal')).toBe('multiperiod_optimal');
    expect(percent(0.256)).toBe('26%');
  });
});

describe('App', () => {
  it('shows the welcome state and labelled controls', () => {
    render(<App />);
    expect(screen.getByRole('heading', { name: 'Operations overview' })).toBeInTheDocument();
    expect(screen.getByLabelText(/Scenario seed/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Archetype/)).toBeInTheDocument();
  });

  it('renders results with the selected policy', async () => {
    vi.stubGlobal('fetch', respond(run()));
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(await screen.findByLabelText('Selected policy')).toHaveTextContent('Optimized (MILP)');
    expect(screen.queryByText(/Fallback used/)).not.toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Recommended transfers' })).toBeInTheDocument();
    expect(screen.getByText('26%')).toBeInTheDocument();
  });

  it('surfaces the fallback reason', async () => {
    const r = run({ planner_diagnostics: { selected_policy: 'greedy', fallback_used: true, fallback_reason: 'multiperiod_milp rejected: replay failed' } });
    vi.stubGlobal('fetch', respond(r));
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(await screen.findByText(/replay failed/)).toBeInTheDocument();
    expect(screen.getByLabelText('Selected policy')).toHaveTextContent('Greedy heuristic');
  });

  it('shows API errors as an alert', async () => {
    vi.stubGlobal('fetch', respond({ detail: 'Planner is busy' }, false, 503));
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Planner is busy');
  });

  it('rejects a transfer and updates the plan', async () => {
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run() })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ plan: { status: 'greedy', orders: [], transfers: [] }, metrics, selection: { selected_policy: 'greedy', fallback_used: true, fallback_reason: 'x' } }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: /Reject transfer T1/ }));
    await waitFor(() => expect(screen.getByText('No feasible transfer actions in this scenario.')).toBeInTheDocument());
    expect(f.mock.calls[1][0]).toContain('/reject-transfer');
  });

  it('asks the assistant', async () => {
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run() })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ answer: 'Plan leaves 5 unmet units.', evidence: { a: 1 } }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Ask' }));
    expect(await screen.findByText(/Plan leaves 5 unmet units/)).toBeInTheDocument();
  });

  it('runs a what-if simulation and loads batch inventory', async () => {
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run() })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ counterfactual: true, original_scenario_unchanged: true, assumptions: { demand_multiplier: 1.25, budget: 1000000, supplier_lead_time_delta: 0, close_routes: [] }, plan: { status: 'multiperiod_optimal', orders: [], transfers: [] }, metrics: { unmet_units: 8, expired_units: 1, safety_shortfall_unit_days: 12 }, baseline: base, selection: { selected_policy: 'multiperiod_milp', fallback_used: false, fallback_reason: null } }) })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ inventory: [{ facility_id: 'F1', medicine_id: 'M1', batch_id: 'B1', quantity: 50, expiry_day: 20 }], demand_history: [], future_demand_hidden: true }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Run what-if' }));
    expect(await screen.findByText(/Counterfactual policy:/)).toBeInTheDocument();
    expect(f.mock.calls[1][0]).toContain('/what-if');
    await userEvent.click(screen.getByRole('button', { name: 'Load batch inventory' }));
    expect(await screen.findByRole('table', { name: 'Batch inventory table (scrollable)' })).toBeInTheDocument();
    expect(f.mock.calls[2][0]).toContain('/detail');
  });
});

describe('Astra revision handling', () => {
  it('uses the actual risk horizon', async () => {
    const original = run();
    original.forecast_summary[0].risk_horizon_days = 14;
    vi.stubGlobal('fetch', respond(original));
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(await screen.findByRole('columnheader', { name: 'Stockout risk · 14d' })).toBeInTheDocument();
  });

  it('sends the revision and refreshes after a conflicting edit', async () => {
    const updated = run({ revision: 2, plan: { status: 'greedy', transfers: [], orders: [] } });
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run({ revision: 1 }) })
      .mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({ detail: 'Stale plan revision' }) })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => updated });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: /Reject transfer T1/ }));
    expect(await screen.findByText(/Plan refreshed after a revision conflict/)).toBeInTheDocument();
    expect(JSON.parse(f.mock.calls[1][1].body)).toEqual({ shipment_id: 'T1', revision: 1 });
    expect(f.mock.calls[2][0]).toBe('/api/scenarios/s1');
    expect(screen.getByText('No feasible transfer actions in this scenario.')).toBeInTheDocument();
  });

  it('clears an old assistant answer on scenario replacement', async () => {
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run() })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => ({ answer: 'Old scenario evidence', evidence: {} }) })
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => run({ scenario_id: 's2' }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Ask' }));
    expect(await screen.findByText('Old scenario evidence')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await waitFor(() => expect(screen.queryByText('Old scenario evidence')).not.toBeInTheDocument());
  });
});

describe('integrated request lifecycle', () => {
  it('locks competing scenario creation while a transfer is being re-optimized', async () => {
    let resolveReject: (value: unknown) => void = () => {};
    const pending = new Promise(res => { resolveReject = res; });
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => run() })
      .mockReturnValueOnce(pending)
      .mockResolvedValueOnce({ ok: true, json: async () => run({ scenario_id: 's2', metrics: { ...metrics, unmet_units: 7777 } }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: /Reject transfer T1/ }));
    expect(screen.getByRole('button', { name: 'Run scenario' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(f).toHaveBeenCalledTimes(2);
    resolveReject({ ok: true, json: async () => ({ plan: { status: 'greedy', orders: [], transfers: [] }, metrics, selection: { selected_policy: 'greedy' } }) });
    await screen.findByText('Transfer rejected and plan re-optimized.');
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    expect(await screen.findByText('7,777')).toBeInTheDocument();
  });
  it('aborts a pending scenario request on unmount', async () => {
    const f = vi.fn().mockReturnValue(new Promise(() => {}));
    vi.stubGlobal('fetch', f);
    const { unmount } = render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    const signal: AbortSignal = f.mock.calls[0][1].signal;
    expect(signal.aborted).toBe(false);
    unmount();
    expect(signal.aborted).toBe(true);
  });
  it('aborts obsolete assistant requests when changing the scenario', async () => {
    let resolveAssistant: (value: unknown) => void = () => {};
    const f = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => run() })
      .mockReturnValueOnce(new Promise(res => { resolveAssistant = res; }))
      .mockResolvedValueOnce({ ok: true, json: async () => run({ scenario_id: 's2' }) });
    vi.stubGlobal('fetch', f);
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Ask' }));
    const signal: AbortSignal = f.mock.calls[1][1].signal;
    await userEvent.click(screen.getByRole('button', { name: 'Run scenario' }));
    await waitFor(() => expect(signal.aborted).toBe(true));
    resolveAssistant({ ok: true, json: async () => ({ answer: 'Obsolete evidence', evidence: {} }) });
    expect(screen.queryByText('Obsolete evidence')).not.toBeInTheDocument();
  });
});

