from __future__ import annotations

from dataclasses import dataclass


def _nonnegative_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer (bool is not accepted)")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")


@dataclass(frozen=True, slots=True)
class Batch:
    """A medicine batch; expiry_day is the first day it is unusable."""
    batch_id: str
    facility_id: str
    medicine_id: str
    quantity: int
    expiry_day: int

    def __post_init__(self) -> None:
        _nonnegative_int("quantity", self.quantity)
        _nonnegative_int("expiry_day", self.expiry_day)


@dataclass(frozen=True, slots=True)
class Arrival:
    """Committed incoming lot. Lots arriving on/after expiry are accepted but unusable."""
    arrival_id: str
    facility_id: str
    medicine_id: str
    quantity: int
    arrival_day: int
    expiry_day: int

    def __post_init__(self) -> None:
        _nonnegative_int("quantity", self.quantity)
        _nonnegative_int("arrival_day", self.arrival_day)
        _nonnegative_int("expiry_day", self.expiry_day)


@dataclass(frozen=True, slots=True)
class Shipment:
    """Transfer of an origin batch; dispatch removes stock before that day's demand."""
    shipment_id: str
    batch_id: str
    medicine_id: str
    source_facility_id: str
    destination_facility_id: str
    quantity: int
    dispatch_day: int
    transit_days: int
    expiry_day: int

    def __post_init__(self) -> None:
        _nonnegative_int("quantity", self.quantity)
        _nonnegative_int("dispatch_day", self.dispatch_day)
        _nonnegative_int("transit_days", self.transit_days)
        _nonnegative_int("expiry_day", self.expiry_day)
        if not self.shipment_id or not self.batch_id:
            raise ValueError("shipment_id and batch_id are required")
        if self.source_facility_id == self.destination_facility_id:
            raise ValueError("shipment source and destination must differ")
        if self.arrival_day + 1 > self.expiry_day and self.quantity:
            raise ValueError("shipment has no usable day at destination")

    @property
    def arrival_day(self) -> int:
        return self.dispatch_day + self.transit_days


@dataclass(frozen=True, slots=True)
class DailyDemand:
    facility_id: str
    medicine_id: str
    day: int
    quantity: int

    def __post_init__(self) -> None:
        _nonnegative_int("day", self.day)
        _nonnegative_int("quantity", self.quantity)


@dataclass(frozen=True, slots=True)
class SafetyStock:
    facility_id: str
    medicine_id: str
    quantity: int

    def __post_init__(self) -> None:
        _nonnegative_int("quantity", self.quantity)
