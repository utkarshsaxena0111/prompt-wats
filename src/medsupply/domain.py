"""Immutable planning inputs and domain contracts.

Static validation does not certify day-by-day executability. The FEFO replay
and donor-stress checks in the service remain the final execution authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING


LotKey = tuple[str, str, str]
Pair = tuple[str, str]


def _integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _identifier(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _money(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value) and value >= 0
    except OverflowError:
        return False


@dataclass(frozen=True, slots=True)
class MedicineSpec:
    medicine_id: str
    unit_cost: float
    shelf_life_days: int
    cold_chain_required: bool = False
    pack_size: int = 1
    min_shelf_life_on_receipt: int = 1
    disposal_cost_per_unit: float = 0.0
    clinical_penalty_per_unit: float | None = None

    def __post_init__(self) -> None:
        if (not _identifier(self.medicine_id) or not _money(self.unit_cost)
                or not all(_integer(v) for v in (self.shelf_life_days, self.pack_size,
                                                 self.min_shelf_life_on_receipt))
                or self.shelf_life_days < 1 or self.pack_size < 1
                or self.min_shelf_life_on_receipt < 0
                or not _money(self.disposal_cost_per_unit)
                or (self.clinical_penalty_per_unit is not None
                    and not _money(self.clinical_penalty_per_unit))):
            raise ValueError('invalid medicine specification')


@dataclass(frozen=True, slots=True)
class SupplierSpec:
    supplier_id: str
    medicine_ids: tuple[str, ...]
    lead_time_days: int
    unit_cost: float
    minimum_order_quantity: int = 1
    pack_size: int = 1
    daily_capacity: int = 10**9
    cold_chain_capable: bool = True

    def __post_init__(self) -> None:
        if (not _identifier(self.supplier_id)
                or not all(_identifier(v) for v in self.medicine_ids)
                or not all(_integer(v) for v in (self.lead_time_days, self.minimum_order_quantity,
                                                 self.pack_size, self.daily_capacity))
                or self.lead_time_days < 0
                or self.minimum_order_quantity < 1 or self.pack_size < 1
                or self.daily_capacity < 0 or not _money(self.unit_cost)):
            raise ValueError('invalid supplier specification')


@dataclass(frozen=True, slots=True)
class FacilitySpec:
    facility_id: str
    cold_chain_capable: bool = False
    storage_capacity: int = 10**9

    def __post_init__(self) -> None:
        if not _identifier(self.facility_id) or not _integer(self.storage_capacity) or self.storage_capacity < 0:
            raise ValueError('invalid facility specification')


@dataclass(frozen=True, slots=True)
class RouteSpec:
    source_facility_id: str
    destination_facility_id: str
    transit_days: int
    transport_cost_per_unit: float
    max_daily_units: int
    cold_chain_available: bool = False
    fixed_dispatch_cost: float = 0.0

    def __post_init__(self) -> None:
        if (not _identifier(self.source_facility_id) or not _identifier(self.destination_facility_id)
                or self.source_facility_id == self.destination_facility_id
                or not _integer(self.transit_days) or not _integer(self.max_daily_units)
                or self.transit_days < 1 or self.max_daily_units < 0
                or not _money(self.transport_cost_per_unit)
                or not _money(self.fixed_dispatch_cost)):
            raise ValueError('invalid route')


@dataclass(frozen=True, slots=True)
class ProcurementOrder:
    order_id: str
    supplier_id: str
    facility_id: str
    medicine_id: str
    quantity: int
    order_day: int
    arrival_day: int
    expiry_day: int
    unit_cost: float


@dataclass(frozen=True, slots=True)
class TransferAction:
    shipment_id: str
    batch_id: str
    medicine_id: str
    source_facility_id: str
    destination_facility_id: str
    quantity: int
    dispatch_day: int
    transit_days: int
    expiry_day: int


@dataclass(frozen=True, slots=True)
class Plan:
    transfers: tuple[TransferAction, ...] = ()
    orders: tuple[ProcurementOrder, ...] = ()
    status: str = 'heuristic'
    objective_value: float | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str


# Lazy compatibility export keeps direct validation imports acyclic at runtime.
if TYPE_CHECKING:
    from .validation import validate_plan as validate_plan


def __getattr__(name: str):
    if name == 'validate_plan':
        from .validation import validate_plan
        return validate_plan
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
