import type { AssistantAnswer, Diagnostics, Metrics, Plan, Run, ScenarioDetail, WhatIfParams, WhatIfResult } from './types';

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); this.name = "ApiError"; }
}

async function call<T>(path: string, body?: unknown, method: 'POST' | 'GET' = 'POST', signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, method === 'GET'
    ? { method: 'GET', signal }
    : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal });
  if (!response.ok) {
    let detail = response.statusText;
    try { const j = await response.json(); detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* non-JSON body */ }
    throw new ApiError(detail || `Request failed (${response.status})`, response.status);
  }
  return response.json() as Promise<T>;
}

export const createScenario = (seed: number, archetype: string, signal?: AbortSignal) =>
  call<Run>('/api/scenarios', { seed, archetype, facilities: 4, medicines: 3, horizon: 14, budget: 1_000_000 }, 'POST', signal);

export const getScenario = (id: string, signal?: AbortSignal) =>
  call<Run>(`/api/scenarios/${encodeURIComponent(id)}`, undefined, 'GET', signal);

export const rejectTransfer = (id: string, shipmentId: string, revision?: number, signal?: AbortSignal) =>
  call<{ plan: Plan; metrics: Metrics; selection: Diagnostics; revision?: number; planner_diagnostics?: Diagnostics }>(
    `/api/scenarios/${encodeURIComponent(id)}/reject-transfer`, { shipment_id: shipmentId, revision }, 'POST', signal);

export const askAssistant = (id: string, question: string, signal?: AbortSignal) =>
  call<AssistantAnswer>(`/api/scenarios/${encodeURIComponent(id)}/assistant`, { question }, 'POST', signal);

export const runWhatIf = (id: string, params: WhatIfParams, signal?: AbortSignal) =>
  call<WhatIfResult>(`/api/scenarios/${encodeURIComponent(id)}/what-if`, params, 'POST', signal);

export const getScenarioDetail = (id: string, signal?: AbortSignal) =>
  call<ScenarioDetail>(`/api/scenarios/${encodeURIComponent(id)}/detail`, undefined, 'GET', signal);
