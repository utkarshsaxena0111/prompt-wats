export interface Metrics {
  unmet_units: number; expired_units: number; safety_shortfall_unit_days: number;
  served_units?: number; demand_units?: number;
}
export interface Transfer {
  shipment_id: string; batch_id: string; medicine_id: string; source_facility_id: string;
  destination_facility_id: string; quantity: number; dispatch_day: number; transit_days: number;
}
export interface Order {
  order_id: string; supplier_id: string; facility_id: string; medicine_id: string; quantity: number; arrival_day: number;
}
export interface Plan { status: string; transfers: Transfer[]; orders: Order[]; warnings?: string[] }
export interface ForecastRow {
  facility_id: string; medicine_id: string; pattern: string; model: string;
  forecast_total: number; stockout_risk_30d: number; risk_horizon_days?: number;
}
export interface Diagnostics {
  multiperiod_status?: string; selected_policy?: string; fallback_used?: boolean; fallback_reason?: string | null;
}
export interface Run {
  scenario_id: string; revision?: number; metrics: Metrics; baseline: Metrics; plan: Plan;
  forecast_summary: ForecastRow[]; planner_diagnostics?: Diagnostics;
}
export interface AssistantAnswer { answer: string; evidence: unknown }
export interface WhatIfParams {
  demand_multiplier: number;
  budget: number | null;
  supplier_lead_time_delta: number;
  close_routes: string[];
}
export interface WhatIfResult {
  counterfactual: boolean; source_revision?: number;
  original_scenario_unchanged: boolean;
  assumptions: WhatIfParams;
  plan: Plan;
  metrics: Metrics;
  baseline: Metrics | null;
  selection: Diagnostics;
}
export interface InventoryBatch {
  facility_id: string;
  medicine_id: string;
  batch_id: string;
  quantity: number;
  expiry_day: number;
}
export interface ScenarioDetail {
  inventory: InventoryBatch[];
  demand_history: { facility_id: string; medicine_id: string; day: number; quantity: number }[];
  future_demand_hidden: boolean;
}
