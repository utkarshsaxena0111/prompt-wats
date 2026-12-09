import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { ForecastTable, InventoryPanel, PAGE_SIZE, ProcurementTable, TransfersTable } from './Tables';
import type { ForecastRow, InventoryBatch, Order, Transfer } from '../types';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const sizes = [0, 1, 12, 13, 100, 1000];
const transfers = (n: number): Transfer[] => Array.from({ length: n }, (_, i) => ({
  shipment_id: `T-${i}`, batch_id: `LOT-${i}`, medicine_id: `M-${i}`, source_facility_id: 'A',
  destination_facility_id: 'B', quantity: i + 1, dispatch_day: 0, transit_days: 1,
}));
const orders = (n: number): Order[] => Array.from({ length: n }, (_, i) => ({
  order_id: `O-${i}`, supplier_id: 'S', facility_id: 'A', medicine_id: `M-${i}`,
  quantity: i + 1, arrival_day: 1,
}));
const forecasts = (n: number): ForecastRow[] => Array.from({ length: n }, (_, i) => ({
  facility_id: 'A', medicine_id: `M-${i}`, pattern: 'smooth', model: 'ses',
  forecast_total: i + 1, stockout_risk_30d: 0.5, risk_horizon_days: 14,
}));
const inventory = (n: number): InventoryBatch[] => Array.from({ length: n }, (_, i) => ({
  facility_id: 'A', medicine_id: `M-${i}`, batch_id: `LOT-${i}`, quantity: i + 1, expiry_day: 10,
}));

// Visit every page; ensure at most 12 records are mounted and each record appears exactly once.
function assertAllReachable(name: string, n: number) {
  const nav = screen.getByRole('navigation', { name: `${name} pagination` });
  if (n === 0) {
    expect(within(nav).getByRole('status')).toHaveTextContent('0 records');
    expect(within(nav).queryByRole('button')).not.toBeInTheDocument();
    return;
  }
  const found: string[] = [];
  const pages = Math.ceil(n / PAGE_SIZE);
  for (let p = 0; p < pages; p++) {
    const table = screen.getByRole('table');
    const dataRows = within(table).getAllByRole('row').slice(1);
    expect(dataRows.length).toBe(Math.min(PAGE_SIZE, n - p * PAGE_SIZE));
    const codes = dataRows.map(row => within(row).getAllByRole('cell')
      .find(cell => /^M-\d+/.test(cell.textContent ?? ''))?.textContent?.match(/^M-\d+/)?.[0]);
    expect(codes.every(Boolean)).toBe(true);
    found.push(...codes.map(code => code!));
    expect(within(nav).getByRole('status')).toHaveTextContent(`of ${n}`);
    if (p + 1 < pages) fireEvent.click(within(nav).getByRole('button', { name: `Next ${name} page` }));
  }
  expect(found).toEqual(Array.from({ length: n }, (_, i) => `M-${i}`));
  if (pages > 1) {
    expect(within(nav).getByRole('button', { name: `Next ${name} page` })).toBeDisabled();
    fireEvent.click(within(nav).getByRole('button', { name: `Previous ${name} page` }));
    expect(within(nav).getByRole('button', { name: `Next ${name} page` })).toBeEnabled();
  }
}

describe('bounded, accessible result tables', () => {
  it.each(sizes)('makes all %i transfers reachable', n => {
    render(<TransfersTable transfers={transfers(n)} busy={false} onReject={vi.fn()} />);
    assertAllReachable('transfer', n);
  }, 60000);
  it.each(sizes)('makes all %i procurement orders reachable', n => {
    render(<ProcurementTable orders={orders(n)} />);
    assertAllReachable('procurement', n);
  }, 60000);
  it.each(sizes)('makes all %i forecast rows reachable', n => {
    render(<ForecastTable rows={forecasts(n)} />);
    assertAllReachable('forecast', n);
  }, 60000);
  it.each(sizes)('makes all %i inventory lots reachable', async n => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ inventory: inventory(n), demand_history: [], future_demand_hidden: true }) }));
    render(<InventoryPanel scenarioId="s1" onError={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Load batch inventory' }));
    await screen.findByRole('navigation', { name: 'inventory pagination' });
    assertAllReachable('inventory', n);
  }, 60000);
  it('rejects the exact transfer on a later page and clamps page after results shrink', () => {
    const onReject = vi.fn();
    const { rerender } = render(<TransfersTable transfers={transfers(13)} busy={false} onReject={onReject} />);
    fireEvent.click(screen.getByRole('button', { name: 'Next transfer page' }));
    fireEvent.click(screen.getByRole('button', { name: /Reject transfer T-12 and re-optimize/ }));
    expect(onReject).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledWith('T-12');
    rerender(<TransfersTable transfers={transfers(1)} busy={false} onReject={onReject} />);
    expect(screen.getByRole('button', { name: /Reject transfer T-0 and re-optimize/ })).toBeInTheDocument();
  });
});
