// Mirrors backend/app/models.py (PropertyReport). Only the fields the UI reads are typed strictly.

export type Classification = "Highly efficient" | "Good" | "Moderate" | "Poor" | "Very poor";
export type Suitability = "High" | "Medium" | "Low";

export interface FuelKwh {
  electricity_kwh: number | null;
  gas_kwh: number | null;
  total_kwh: number | null;
}

export interface ScoreComponent {
  key: string;
  label: string;
  weight: number;
  sub_score: number;
  contribution: number;
  points_lost: number;
  input_summary: string;
  imputed: boolean;
}

export interface Recommendation {
  rank: number;
  retrofit_id: string;
  name: string;
  suitability: Suitability;
  reason: string;
  order_rationale: string;
  individual_saving: FuelKwh;
  indicative_cost_gbp: { low?: number; high?: number; median?: number } | null;
  cost_source: string | null;
  model_probability: number | null;
  impact_source: string;
}

export interface Report {
  meta: { report_id: string; property_id: string; generated_at: string; data_as_of: string | null; data_label: string | null; disclaimer: string };
  property_summary: Record<string, string | null>;
  data_quality: {
    months_available: number;
    months_missing: string[];
    annualisation: string;
    imputed_fields: string[];
    warnings: string[];
    scenario_notes: string[];
  };
  baseline_energy: {
    electricity_kwh_yr: number | null;
    gas_kwh_yr: number | null;
    purchased_kwh_yr: number | null;
    intensity_kwh_m2: number | null;
    source: "metered" | "modelled" | "unavailable";
    space_heating_kwh_yr: number | null;
  };
  green_home_score: {
    score: number;
    score_unrounded: number;
    classification: Classification;
    score_range: { low: number; high: number };
    components: ScoreComponent[];
  };
  poor_performance: { is_poor: boolean; key_issues: { code: string; text: string }[] };
  improvement_potential: { available: boolean; pct: number | null; reason: string | null };
  recommendations: Recommendation[];
  excluded_retrofits: { retrofit_id: string; name: string; reason: string }[];
  package: {
    retrofits: string[];
    after_energy: FuelKwh;
    savings: FuelKwh;
    sum_of_individual_kwh: number | null;
    interaction_adjustment_kwh: number | null;
    label: string;
    basis?: string | null;
  };
  packages?: PackageRanking | null;
  carbon: {
    available: boolean;
    factors: { fuel: string; kg_co2e_per_kwh: number; source: string }[];
    per_fuel: { fuel: string; delta_kwh: number | null; delta_kg_co2e: number | null }[];
    total_kg_co2e_yr: number | null;
    total_t_co2e_yr: number | null;
    formula: string;
  };
  score_after: { score: number | null; classification: Classification | null; sap_after: number | null };
  property_value: {
    available: boolean;
    baseline_gbp: number | null;
    baseline_source: string | null;
    rating_before: string | null;
    rating_after: string | null;
    uplift_pct: { low: number; high: number } | null;
    value_range_gbp: { low: number; high: number } | null;
    caveat: string;
  };
  explanation: {
    text: string;
    generator: "template" | "llm";
    question: string | null;
    grounding: { numbers_found: number; numbers_verified: number; grounded_pct: number; unsupported: string[] };
    model: string | null;
    provider: string | null;
    latency_ms: number | null;
    attempts: Record<string, unknown>[];
  };
  customer_memory: {
    customer_id: string | null;
    rejected_retrofits: string[];
    notes: string[];
    effect: string[];
    events: { kind: string; payload: Record<string, unknown>; at: string }[];
  };
  scenario: {
    parser: string;
    mode: string;
    retrofit_ids: string[];
    scenario: string[];
    description: string;
    understood: boolean;
    model?: string | null;
  } | null;
}

export interface PropertyListItem {
  property_id: string;
  label: string;
  property_type: string | null;
  region: string | null;
  scenario: string | null;
  source: "demo" | "epc" | "mine";
  epc_band: string | null;
}

export interface PortfolioRow {
  property_id: string;
  property_type: string | null;
  region: string | null;
  score: number;
  classification: Classification;
  improvement_potential_pct: number | null;
  baseline_source: string | null;
  key_issues: string[];
  top_retrofits: string[];
  label?: string | null;
  source?: "demo" | "epc" | null;
  epc_band?: string | null;
  score_after?: number | null;
  carbon_t_co2e_yr?: number | null;
  net_kwh_saving?: number | null;
  value_uplift_pct?: { low: number; high: number } | null;
}

export interface Memory {
  rejected_retrofits: string[];
  notes: string[];
  constraints: Record<string, unknown> | null;
  completed_retrofits: { retrofit: string; completion_date?: string | null }[];
  events: { kind: string; payload: Record<string, unknown>; at: string }[];
}

export interface HistoryRow {
  report_id: string;
  property_id: string;
  is_whatif: boolean;
  scenario: string[] | null;
  question: string | null;
  score: number;
  classification: Classification;
  score_after: number | null;
  improvement_potential_pct: number | null;
  elec_saving_kwh: number | null;
  gas_saving_kwh: number | null;
  carbon_t_co2e: number | null;
  value_low_gbp: number | null;
  value_high_gbp: number | null;
  generator: string;
  created_at: string;
}

// ---------------------------------------------------------------------------------------------
// My home (backend/app/engines/myhome.py)
// ---------------------------------------------------------------------------------------------
export interface HomeFeatures {
  property_type: string | null;
  floor_area_m2?: number | null;
  year_built?: number | null;
  roof_type: string | null;
  loft_mm: number | null;
  wall_type: string | null;
  glazing_type: string | null;
  glazed_proportion_pct?: number | null;
  solar_pv_kwp: number;
  heating_system: string | null;
  smart_controls: string | null;
  roof_orientation?: string | null;
}

export interface Badge { id: string; name: string; description: string }

export interface GameScore {
  points: number;
  breakdown: { retrofits: number; score_gain: number; carbon: number };
  rule: string;
  level: { name: string; floor: number; next_name: string | null; next_at: number | null; progress_pct: number; levels?: { name: string; at: number }[] };
  badges: Badge[];
  badges_available: Badge[];
  score_baseline: number;
  score_now: number | null;
  score_gain: number;
  carbon_saved_kg: number;
  kwh_saved: number;
}

export interface RankInfo {
  scope: string;
  label: string;
  points: { rank: number; of: number; points: number; tied?: boolean } | null;
  score: { rank: number; of: number; score: number; tied?: boolean } | null;
}

export interface RetrofitOption {
  retrofit_id: string;
  name: string;
  suitability: Suitability;
  reason: string;
  individual_saving: FuelKwh;
  indicative_cost_gbp: { low?: number; high?: number; median?: number } | null;
  applied: boolean;
  applied_on: string | null;
  cost_gbp: number | null;
}

export interface MyHomeDashboard {
  property_id: string;
  label: string;
  neighbourhood: { district: string | null; region: string | null };
  baseline: Report;
  now: Report | null;
  applied: { retrofit_id: string; applied_on: string | null; cost_gbp: number | null; notes: string | null }[];
  options: RetrofitOption[];
  game: GameScore;
  rank: RankInfo;
  model: { before: HomeFeatures; now: HomeFeatures; applied: { retrofit_id: string; name: string; applied_on: string | null }[] };
}

export interface MyHomeListItem {
  property_id: string;
  label: string;
  property_type: string | null;
  region: string | null;
  postcode_district: string | null;
  points: number | null;
  level: string | null;
}

export interface ScopeRank {
  label: string;
  homes: number;
  players: number;
  points: { rank: number; of: number; points: number; tied: boolean } | null;
  score: { rank: number; of: number; score: number; tied: boolean } | null;
}

export type PointsRow = { gap?: false; rank: number; who: string; you: boolean; points: number; level: string; retrofits_applied: number; score_now: number | null; badges: number };
export type ScoreRow = { gap?: false; rank: number; who: string; kind: "epc" | "customer"; score: number; classification: string | null; property_type: string | null; retrofits_applied: number; points: number; level: string; you: boolean };
export type GapRow = { gap: true };

export interface Leaderboard {
  scope: "district" | "region" | "all";
  auto_scope: "district" | "region" | "all";
  label: string;
  neighbourhood: { district: string | null; region: string | null };
  points_board: (PointsRow | GapRow)[];
  score_board: (ScoreRow | GapRow)[];
  you: RankInfo;
  ranks: Record<"district" | "region" | "all", ScopeRank>;
  sparse: { is_sparse: boolean; homes: number; suggest: "district" | "region" | "all" | null; message: string | null };
  rule: string;
  note: string;
}

// Budget-aware multi-objective package ranking (backend engines/optimise.py)
export type PickKey = "recommended" | "best_value" | "max_energy" | "max_carbon" | "max_score";
export type RankedPackage = {
  id: string;
  rank: number;
  retrofits: string[];
  names: string[];
  cost: { low: number; mid: number; high: number; gross_mid: number; grant_gbp: number; grants: { id: string; name: string; amount_gbp: number }[] };
  savings: FuelKwh;
  interaction_adjustment_kwh: number;
  bill_saving_gbp_yr: { electricity: number; gas: number; total: number };
  payback_years: number | null;
  savings_per_pound: number | null;
  kwh_per_1000_gbp: number | null;
  co2e_t_yr: number | null;
  sap_after: number | null;
  band_after: string | null;
  score_after: number;
  classification_after: string;
  score_gain: number;
  suitability: { weakest: "High" | "Medium" | "Low"; factor: number };
  within_budget: boolean;
  fits_at_high_estimate: boolean;
  pareto: boolean;
  balanced_score: number;
};
export type PackageRanking = {
  method: string;
  budget_gbp: number | null;
  budget_source: string | null;
  include_grants: boolean;
  min_suitability: string;
  prices: { electricity_gbp_per_kwh: number; gas_gbp_per_kwh: number; source: string };
  weights: Record<string, number>;
  pick_labels: Record<PickKey, string>;
  evaluated: number;
  within_budget: number;
  pareto_count: number;
  picks: Partial<Record<PickKey, string>>;
  packages: RankedPackage[];
  frontier: { id: string; cost: number; bill: number; kwh: number; co2e: number | null; within_budget: boolean; pareto: boolean }[];
  note: string | null;
  plan?: string[];
  plan_basis?: string | null;
};
