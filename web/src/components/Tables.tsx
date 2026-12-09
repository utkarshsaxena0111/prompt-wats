import { useRef, useState } from 'react';
import { getScenarioDetail } from '../api';
import { errorMessage, isAbortError, useRequestGuard } from '../hooks';
import type { ForecastRow, InventoryBatch, Order, Transfer } from '../types';
import { percent } from '../utils';

// Small bounded DOM; every result is reachable by standard keyboard-operable buttons.
export const PAGE_SIZE = 12;

function useTablePage<T>(items: readonly T[]) {
  const [requestedPage, setRequestedPage] = useState(0);
  const pageCount = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const page = Math.min(requestedPage, pageCount - 1);
  const start = page * PAGE_SIZE;
  return { page, pageCount, setPage: setRequestedPage, start, total: items.length,
    visible: items.slice(start, start + PAGE_SIZE) };
}

type PageControls = { page: number; pageCount: number; start: number; total: number; setPage: (page: number) => void };

function Pagination({ name, page, pageCount, start, total, setPage }: PageControls & { name: string }) {
  return (
    <nav className="pagination" aria-label={`${name} pagination`}>
      <span role="status" aria-live="polite">
        {total === 0 ? '0 records' : `Showing ${start + 1}–${Math.min(start + PAGE_SIZE, total)} of ${total}`}
      </span>
      {pageCount > 1 && <div className="pagination-buttons">
        <button type="button" onClick={() => setPage(page - 1)} disabled={page === 0} aria-label={`Previous ${name} page`}>Previous</button>
        <span>Page {page + 1} of {pageCount}</span>
        <button type="button" onClick={() => setPage(page + 1)} disabled={page + 1 === pageCount} aria-label={`Next ${name} page`}>Next</button>
      </div>}
    </nav>
  );
}

export function TransfersTable({ transfers, busy, onReject }: { transfers: Transfer[]; busy: boolean; onReject: (id: string) => void }) {
  const pagination = useTablePage(transfers);
  return (
    <div className="panel" id="redistribution">
      <div className="panelhead"><div><h2>Recommended transfers</h2><p>Batch traceable · route constrained</p></div></div>
      {transfers.length === 0 ? <div className="empty">No feasible transfer actions in this scenario.</div> : (
        <div className="tablewrap" tabIndex={0} role="region" aria-label="Transfers table (scrollable)"><table>
          <caption className="sr">Recommended transfers</caption>
          <thead><tr><th scope="col">Medicine / lot</th><th scope="col">From → To</th><th scope="col">Qty</th><th scope="col">Arrival</th><th scope="col">Action</th></tr></thead>
          <tbody>{pagination.visible.map(t => (
            <tr key={t.shipment_id}>
              <td>{t.medicine_id}<small>{t.batch_id}</small></td>
              <td>{t.source_facility_id} → {t.destination_facility_id}</td>
              <td>{t.quantity}</td><td>Day {t.dispatch_day + t.transit_days}</td>
              <td><button className="reject" onClick={() => onReject(t.shipment_id)} disabled={busy} aria-label={`Reject transfer ${t.shipment_id} and re-optimize`}>{busy ? 'Re-optimizing…' : 'Reject & re-optimize'}</button></td>
            </tr>))}</tbody>
        </table></div>)}
      <Pagination name="transfer" {...pagination} />
    </div>
  );
}

export function ProcurementTable({ orders }: { orders: Order[] }) {
  const pagination = useTablePage(orders);
  return (
    <div className="panel" id="procurement">
      <div className="panelhead"><div><h2>Procurement plan</h2><p>Supplier and lead-time aware</p></div></div>
      {orders.length === 0 ? <div className="empty">No procurement orders recommended.</div> : (
        <div className="tablewrap" tabIndex={0} role="region" aria-label="Procurement table (scrollable)"><table>
          <caption className="sr">Procurement orders</caption>
          <thead><tr><th scope="col">Medicine</th><th scope="col">Supplier</th><th scope="col">Qty</th><th scope="col">Arrival</th></tr></thead>
          <tbody>{pagination.visible.map(o => (
            <tr key={o.order_id}><td>{o.medicine_id}<small>{o.facility_id}</small></td><td>{o.supplier_id}</td><td>{o.quantity}</td><td>Day {o.arrival_day}</td></tr>))}</tbody>
        </table></div>)}
      <Pagination name="procurement" {...pagination} />
    </div>
  );
}

export function ForecastTable({ rows }: { rows: ForecastRow[] }) {
  const pagination = useTablePage(rows);
  return (
    <section className="panel" id="inventory" aria-labelledby="forecast-heading">
      <div className="panelhead"><div><h2 id="forecast-heading">Forecast portfolio</h2><p>Historical-only model selection by medicine and facility</p></div></div>
      <div className="tablewrap" tabIndex={0} role="region" aria-label="Forecast table (scrollable)"><table>
        <caption className="sr">Forecast and stockout risk by facility and medicine</caption>
        <thead><tr><th scope="col">Facility</th><th scope="col">Medicine</th><th scope="col">Demand pattern</th><th scope="col">Selected model</th><th scope="col">Forecast total</th><th scope="col">Stockout risk · {rows[0]?.risk_horizon_days ?? 30}d</th></tr></thead>
        <tbody>{pagination.visible.map(x => (
          <tr key={JSON.stringify([x.facility_id, x.medicine_id])}><td>{x.facility_id}</td><td>{x.medicine_id}</td><td><span className="tag">{x.pattern}</span></td><td>{x.model}</td><td>{Math.round(x.forecast_total)}</td><td>{percent(x.stockout_risk_30d)}</td></tr>))}</tbody>
      </table></div>
      <Pagination name="forecast" {...pagination} />
    </section>
  );
}

export function InventoryPanel({ scenarioId, onError }: { scenarioId: string; onError: (m: string) => void }) {
  const [batches, setBatches] = useState<InventoryBatch[] | null>(null);
  const [busy, setBusy] = useState(false);
  const pagination = useTablePage(batches ?? []);
  const begin = useRequestGuard();
  const pending = useRef(false);

  async function load() {
    if (pending.current) return;
    pending.current = true;
    const signal = begin();
    setBusy(true);
    onError('');
    try {
      const detail = await getScenarioDetail(scenarioId, signal);
      if (!signal.aborted) { setBatches(detail.inventory); pagination.setPage(0); }
    } catch (e) {
      if (!signal.aborted && !isAbortError(e)) onError(errorMessage(e, 'Failed to load inventory detail.'));
    } finally {
      if (!signal.aborted) { pending.current = false; setBusy(false); }
    }
  }

  return (
    <section className="panel" id="batches" aria-labelledby="batches-heading">
      <div className="panelhead">
        <div>
          <h2 id="batches-heading">Batch inventory</h2>
          <p>Starting lot quantities and expiry days (held-out future demand stays hidden)</p>
        </div>
        <button type="button" onClick={load} disabled={busy}>
          {busy ? 'Loading…' : batches ? 'Refresh inventory' : 'Load batch inventory'}
        </button>
      </div>
      {batches && (
        batches.length === 0 ? (
          <div className="empty">No inventory batches in this scenario.</div>
        ) : (
          <div className="tablewrap" tabIndex={0} role="region" aria-label="Batch inventory table (scrollable)">
            <table aria-label="Batch inventory table (scrollable)">
              <caption className="sr">Batch-level starting inventory and expiry days</caption>
              <thead><tr><th scope="col">Facility</th><th scope="col">Medicine</th><th scope="col">Batch</th><th scope="col">Qty</th><th scope="col">Expiry day</th></tr></thead>
              <tbody>
                {pagination.visible.map(b => (
                  <tr key={JSON.stringify([b.facility_id, b.medicine_id, b.batch_id])}>
                    <td>{b.facility_id}</td>
                    <td>{b.medicine_id}</td>
                    <td>{b.batch_id}</td>
                    <td>{b.quantity}</td>
                    <td>Day {b.expiry_day}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}
      {batches !== null && <Pagination name="inventory" {...pagination} />}
    </section>
  );
}
