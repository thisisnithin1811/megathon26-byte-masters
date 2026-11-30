"""API contract: request and response models (pydantic v2).

These models are the single source of truth for the JSON schemas in /schemas.
Regenerate the schema files with:  python scripts/export_schemas.py
"""
from __future__ import annotations

from typing import List, Literal, Optional, Dict

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------
# Enumerations (kept as Literals so they appear in the JSON schema)
# --------------------------------------------------------------------------
PropertyType = Literal["detached", "semi_detached", "terraced", "flat", "bungalow"]
EpcBand = Literal["A", "B", "C", "D", "E", "F", "G"]
HeatingSystem = Literal[
    "heat_pump", "condensing_gas_boiler", "non_condensing_gas_boiler",
    "electric_storage", "direct_electric", "oil_boiler", "lpg_boiler", "community", "solid_fuel", "other", "none",
]
HeatingFuel = Literal["gas", "electricity", "oil", "lpg", "solid", "biomass", "community", "none"]
RoofType = Literal["pitched", "flat", "dwelling_above", "unknown"]
WallType = Literal["cavity_filled", "cavity_unfilled", "solid_insulated", "solid_uninsulated", "unknown"]
GlazingType = Literal["single", "secondary", "partial_double", "double", "triple", "unknown"]
SmartControls = Literal[
    "none", "programmer", "programmer_roomstat", "programmer_roomstat_trvs",
    "smart_thermostat", "smart_zoned", "unknown",
]
RoofOrientation = Literal["south", "east_west", "north", "unknown"]
Suitability = Literal["High", "Medium", "Low"]
Classification = Literal["Highly efficient", "Good", "Moderate", "Poor", "Very poor"]
MethodStatus = Literal["implemented", "placeholder", "pending_evidence", "not_built"]


# --------------------------------------------------------------------------
# INPUT
# --------------------------------------------------------------------------
class EnergyRating(BaseModel):
    band: Optional[EpcBand] = Field(None, description="Recorded EPC band (A-G)")
    sap_score: Optional[int] = Field(None, ge=1, le=120, description="Recorded SAP points, if known")
    certificate_date: Optional[str] = Field(None, description="ISO date of the EPC")


class Heating(BaseModel):
    system: Optional[HeatingSystem] = None
    fuel: Optional[HeatingFuel] = None
    boiler_age_years: Optional[int] = Field(None, ge=0)


class Insulation(BaseModel):
    roof_type: RoofType = "unknown"
    loft_mm: Optional[int] = Field(None, ge=0, le=600, description="Loft insulation depth in mm")
    wall_type: WallType = "unknown"


class Glazing(BaseModel):
    type: GlazingType = "unknown"
    glazed_proportion_pct: Optional[float] = Field(None, ge=0, le=100, description="Share of windows with multiple glazing")


class Renewables(BaseModel):
    solar_pv_kwp: float = Field(0.0, ge=0)
    solar_thermal: bool = False
    pv_self_consumed_kwh: Optional[float] = Field(None, ge=0, description="Metered/estimated PV used on site per year")


class CurrentValue(BaseModel):
    estimate_gbp: Optional[float] = Field(None, gt=0, description="Current value estimate used as the BASELINE (not a historical sale price)")
    valuation_date: Optional[str] = None
    source: Optional[str] = Field(None, description="e.g. 'hedonic model v0', 'HPI-indexed last sale'")


class MonthlyUsage(BaseModel):
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$", description="YYYY-MM")
    electricity_kwh: Optional[float] = Field(None, ge=0, description="Grid electricity imported")
    gas_kwh: Optional[float] = Field(None, ge=0)


class Constraints(BaseModel):
    listed_building: bool = False
    conservation_area: bool = False
    outdoor_space_for_heat_pump: Optional[bool] = None
    roof_orientation: RoofOrientation = "unknown"
    budget_gbp: Optional[float] = Field(None, ge=0)


class CompletedRetrofit(BaseModel):
    retrofit: str
    completion_date: Optional[str] = None


class PropertyInput(BaseModel):
    """Everything the engines need about one home. All fields are available at prediction time."""
    property_id: str
    customer_id: Optional[str] = None
    property_type: Optional[PropertyType] = None
    year_built: Optional[int] = Field(None, ge=1700, le=2030)
    floor_area_m2: Optional[float] = Field(None, gt=0)
    bedrooms: Optional[int] = Field(None, ge=0)
    region: Optional[str] = Field(None, description="ONS region name (e.g. 'North West') or code (e.g. 'E12000002')")
    postcode_district: Optional[str] = Field(None, description="Outward code, e.g. 'LS8'. Used by the value model")
    energy_rating: EnergyRating = EnergyRating()
    heating: Heating = Heating()
    insulation: Insulation = Insulation()
    glazing: Glazing = Glazing()
    renewables: Renewables = Renewables()
    smart_controls: SmartControls = "unknown"
    current_value: CurrentValue = CurrentValue()
    energy_usage: List[MonthlyUsage] = Field(default_factory=list)
    constraints: Constraints = Constraints()
    completed_retrofits: List[CompletedRetrofit] = Field(default_factory=list)
    data_label: Optional[str] = Field(None, description="e.g. 'synthetic demo record'")


class WhatIfRequest(BaseModel):
    property_id: Optional[str] = Field(None, description="Use a stored property ...")
    property: Optional[PropertyInput] = Field(None, description="... or send the full property")
    retrofits: Optional[List[str]] = Field(None, description="Retrofit ids for the proposed scenario; omit to let the "
                                                               "question be parsed into a scenario")
    question: Optional[str] = Field(None, description="Customer's what-if question in plain words")


class MemoryUpdate(BaseModel):
    constraints: Optional[Constraints] = None
    rejected_retrofits: List[str] = Field(default_factory=list)
    restored_retrofits: List[str] = Field(default_factory=list, description="Previously rejected retrofits to consider again")
    completed_retrofits: List[CompletedRetrofit] = Field(default_factory=list)
    note: Optional[str] = None


# --------------------------------------------------------------------------
# OUTPUT
# --------------------------------------------------------------------------
class FuelKwh(BaseModel):
    electricity_kwh: Optional[float] = None
    gas_kwh: Optional[float] = None
    total_kwh: Optional[float] = None


class Meta(BaseModel):
    report_id: str
    property_id: str
    generated_at: str
    data_as_of: Optional[str]
    data_label: Optional[str]
    methods: Dict[str, MethodStatus]
    disclaimer: str


class DataQuality(BaseModel):
    months_available: int
    months_missing: List[str]
    annualisation: str
    imputed_fields: List[str]
    warnings: List[str] = Field(..., description="Data problems (missing months, zero readings)")
    scenario_notes: List[str] = Field(default_factory=list, description="What-if items that could not be applied, and why")


class BaselineEnergy(BaseModel):
    electricity_kwh_yr: Optional[float]
    gas_kwh_yr: Optional[float]
    purchased_kwh_yr: Optional[float] = Field(None, description="Grid electricity imported + gas")
    demand_kwh_yr: Optional[float] = Field(None, description="Purchased + PV self-consumption")
    intensity_kwh_m2: Optional[float]
    source: Literal["metered", "modelled", "unavailable"] = Field("metered", description="metered = annualised meter data; modelled = NEED model typical use")
    modelled_range_10_90: Optional[Dict[str, List[float]]] = Field(None, description="10-90% range when the baseline is modelled")
    space_heating_kwh_yr: Optional[float] = Field(None, description="Space-heating part of the heating fuel")
    gas_space_heating_kwh_yr: Optional[float]
    gas_space_heating_method: str


class ScoreComponent(BaseModel):
    key: str
    label: str
    weight: float
    sub_score: float
    contribution: float = Field(..., description="weight x sub_score, in score points")
    points_lost: float = Field(..., description="weight x (100 - sub_score)")
    input_summary: str
    imputed: bool


class GreenHomeScore(BaseModel):
    score: int
    score_unrounded: float
    classification: Classification
    score_range: Dict[str, int] = Field(..., description="low/high when inputs were imputed")
    components: List[ScoreComponent]


class Issue(BaseModel):
    code: str
    text: str


class PoorPerformance(BaseModel):
    is_poor: bool
    key_issues: List[Issue]


class ImprovementPotential(BaseModel):
    available: bool
    pct: Optional[float]
    reason: Optional[str]


class Recommendation(BaseModel):
    rank: int
    retrofit_id: str
    name: str
    suitability: Suitability
    reason: str
    order_rationale: str
    individual_saving: FuelKwh = Field(..., description="This retrofit alone vs baseline; negative = increase")
    indicative_cost_gbp: Optional[Dict[str, float]]
    cost_source: Optional[str] = None
    model_probability: Optional[float] = Field(None, description="Share of similar EPC homes for which this measure was recommended")
    impact_source: str
    method_status: MethodStatus


class Excluded(BaseModel):
    retrofit_id: str
    name: str
    reason: str


class Package(BaseModel):
    retrofits: List[str]
    after_energy: FuelKwh
    savings: FuelKwh = Field(..., description="Package vs baseline, with interactions; negative = increase")
    sum_of_individual_kwh: Optional[float]
    interaction_adjustment_kwh: Optional[float]
    steps: List[Dict] = Field(default_factory=list, description="Per-step effect used in the sequential simulation")
    label: str = "Estimate, not a guarantee"
    basis: Optional[str] = Field(None, description="What the plan is: all feasible upgrades, the best package within budget, or a what-if")


class CarbonFactor(BaseModel):
    fuel: str
    kg_co2e_per_kwh: float
    source: str
    status: str


class CarbonPerFuel(BaseModel):
    fuel: str
    delta_kwh: Optional[float]
    delta_kg_co2e: Optional[float]


class Carbon(BaseModel):
    available: bool
    factors: List[CarbonFactor]
    per_fuel: List[CarbonPerFuel]
    total_kg_co2e_yr: Optional[float]
    total_t_co2e_yr: Optional[float]
    formula: str
    label: str


class ScoreAfter(BaseModel):
    score: Optional[int]
    classification: Optional[Classification]
    sap_after: Optional[float] = None
    method_status: MethodStatus


class PropertyValue(BaseModel):
    available: bool
    baseline_gbp: Optional[float]
    baseline_source: Optional[str]
    rating_before: Optional[str]
    rating_after: Optional[str]
    sap_before: Optional[float] = None
    sap_after: Optional[float] = None
    uplift_pct: Optional[Dict[str, float]]
    value_range_gbp: Optional[Dict[str, float]]
    method_status: MethodStatus
    caveat: str


class Grounding(BaseModel):
    numbers_found: int
    numbers_verified: int
    grounded_pct: float
    unsupported: List[str]


class Explanation(BaseModel):
    text: str
    generator: Literal["template", "llm"]
    question: Optional[str]
    grounding: Grounding
    model: Optional[str] = None
    provider: Optional[str] = None
    latency_ms: Optional[int] = None
    attempts: List[Dict] = Field(default_factory=list, description="LLM attempts and their grounding checks")


class CustomerMemory(BaseModel):
    customer_id: Optional[str]
    rejected_retrofits: List[str]
    notes: List[str]
    effect: List[str]
    events: List[Dict] = Field(default_factory=list, description="Memory log, oldest first")


class PropertyReport(BaseModel):
    meta: Meta
    property_summary: Dict[str, Optional[str]]
    data_quality: DataQuality
    baseline_energy: BaselineEnergy
    green_home_score: GreenHomeScore
    poor_performance: PoorPerformance
    improvement_potential: ImprovementPotential
    recommendations: List[Recommendation]
    excluded_retrofits: List[Excluded]
    package: Package
    packages: Optional[Dict] = Field(None, description="Budget-aware multi-objective ranking of upgrade packages "
                                     "(exhaustive search; see engines/optimise.py). None for what-ifs.")
    carbon: Carbon
    score_after: ScoreAfter
    property_value: PropertyValue
    explanation: Explanation
    customer_memory: CustomerMemory
    scenario: Optional[Dict] = Field(None, description="What-if only: how the question was turned into a scenario")


class PortfolioRow(BaseModel):
    property_id: str
    property_type: Optional[str]
    region: Optional[str]
    score: int
    classification: Classification
    improvement_potential_pct: Optional[float]
    baseline_source: Optional[str] = None
    key_issues: List[str]
    top_retrofits: List[str]
    label: Optional[str] = None
    source: Optional[str] = None
    epc_band: Optional[str] = None
    score_after: Optional[int] = None
    carbon_t_co2e_yr: Optional[float] = None
    net_kwh_saving: Optional[float] = None
    value_uplift_pct: Optional[Dict[str, float]] = None
