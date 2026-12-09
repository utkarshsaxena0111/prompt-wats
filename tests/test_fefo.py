from medsupply.fefo import simulate_fefo
from medsupply.models import Arrival, Batch, DailyDemand, SafetyStock


def test_fefo_consumes_earliest_expiry_first():
    result = simulate_fefo(
        [
            Batch("late", "A", "M", 5, 20),
            Batch("early", "A", "M", 5, 3),
        ],
        [DailyDemand("A", "M", 0, 4)],
        horizon_days=1,
    )
    rows = {row.batch_id: row for row in result.batch_daily}
    assert rows["early"].consumed_quantity == 4
    assert rows["late"].consumed_quantity == 0


def test_expiry_occurs_at_start_of_expiry_day():
    result = simulate_fefo(
        [Batch("b1", "A", "M", 5, 1)],
        [DailyDemand("A", "M", 0, 2), DailyDemand("A", "M", 1, 2)],
        horizon_days=2,
    )
    assert result.daily[0].served == 2
    assert result.daily[1].served == 0
    assert result.total_expired == 3


def test_committed_arrival_is_usable_on_arrival_day():
    result = simulate_fefo(
        [],
        [DailyDemand("A", "M", 2, 7)],
        horizon_days=3,
        arrivals=[Arrival("po1", "A", "M", 7, 2, 10)],
    )
    assert result.daily[2].served == 7
    assert result.daily[2].unmet == 0


def test_safety_stock_shortfall_is_reported_after_consumption():
    result = simulate_fefo(
        [Batch("b1", "A", "M", 8, 10)],
        [DailyDemand("A", "M", 0, 5)],
        horizon_days=1,
        safety_stocks=[SafetyStock("A", "M", 5)],
    )
    assert result.daily[0].on_hand == 3
    assert result.daily[0].safety_stock_shortfall == 2


def test_conservation_holds_for_every_batch_day():
    result = simulate_fefo(
        [Batch("b1", "A", "M", 11, 2), Batch("b2", "A", "M", 4, 9)],
        [DailyDemand("A", "M", 0, 3), DailyDemand("A", "M", 1, 8)],
        horizon_days=3,
        arrivals=[Arrival("po1", "A", "M", 6, 1, 7)],
    )
    for row in result.batch_daily:
        assert row.opening_quantity + row.arrival_quantity == (
            row.expired_quantity + row.consumed_quantity + row.closing_quantity
        )


def test_zero_stock_and_zero_demand_are_valid():
    result = simulate_fefo(
        [Batch("empty", "A", "M", 0, 5)],
        [DailyDemand("A", "M", 0, 0)],
        horizon_days=1,
    )
    assert result.total_demand == 0
    assert result.total_unmet == 0


def test_duplicate_batch_and_arrival_ids_are_rejected():
    import pytest

    with pytest.raises(ValueError, match="must not overlap"):
        simulate_fefo(
            [Batch("same", "A", "M", 4, 10)],
            [],
            horizon_days=2,
            arrivals=[Arrival("same", "A", "M", 3, 1, 10)],
        )


def test_unresolved_inventory_is_exposed_not_misreported_as_expired():
    result = simulate_fefo(
        [Batch("b", "A", "M", 100, 40)],
        [DailyDemand("A", "M", day, 1) for day in range(30)],
        horizon_days=30,
    )
    assert result.total_expired == 0  # only expiry observed inside replay window
    assert result.unresolved_batches[0].quantity == 70
    assert result.unresolved_batches[0].expiry_day == 40


def test_projected_waste_extends_replay_through_expiry():
    from medsupply.fefo import project_expiry_waste

    batches = [Batch("b", "A", "M", 100, 40)]
    forecast = [DailyDemand("A", "M", day, 1) for day in range(40)]
    projection = project_expiry_waste(batches, forecast)
    assert len(projection) == 1
    assert projection[0].expired_quantity == 60


def test_unrelated_lots_cannot_reuse_same_batch_label_across_facilities():
    import pytest
    with pytest.raises(ValueError, match="globally unique lot IDs"):
        simulate_fefo(
            [Batch("B1", "A", "M", 5, 9), Batch("B1", "B", "M", 5, 9)],
            [], horizon_days=1,
        )


def test_shipment_preserves_batch_identity_and_conserves_stock():
    from medsupply.models import Shipment

    result = simulate_fefo(
        [Batch("B1", "A", "M", 10, 9)],
        [DailyDemand("B", "M", 1, 4)],
        horizon_days=3,
        shipments=[Shipment("S1", "B1", "M", "A", "B", 5, 0, 1, 9)],
    )
    source = [r for r in result.batch_daily if r.facility_id == "A" and r.day == 0][0]
    dest = [r for r in result.batch_daily if r.facility_id == "B" and r.day == 1][0]
    assert source.shipment_out_quantity == 5
    assert dest.shipment_in_quantity == 5
    assert dest.consumed_quantity == 4
    assert dest.closing_quantity == 1


def test_shipment_rejects_arrival_with_no_usable_day():
    import pytest
    from medsupply.models import Shipment

    with pytest.raises(ValueError, match="no usable day"):
        Shipment("S", "B", "M", "A", "C", 1, 0, 1, 1)


def test_integer_quantities_reject_floats_and_booleans():
    import pytest

    with pytest.raises(TypeError): Batch("b", "A", "M", 1.5, 4)
    with pytest.raises(TypeError): DailyDemand("A", "M", 0, True)
    with pytest.raises(TypeError): SafetyStock("A", "M", 2.0)


def test_arrival_that_is_expired_on_arrival_is_accounted_as_expired():
    result = simulate_fefo(
        [], [], horizon_days=2,
        arrivals=[Arrival("late", "A", "M", 7, 1, 1)],
    )
    assert result.total_expired == 7


def test_pipeline_after_horizon_is_returned_explicitly():
    late = Arrival("late", "A", "M", 7, 5, 20)
    result = simulate_fefo([], [], horizon_days=2, arrivals=[late])
    assert result.pipeline_beyond_horizon == (late,)


def test_duplicate_daily_demand_keys_are_rejected():
    import pytest
    with pytest.raises(ValueError, match="duplicate daily demand"):
        simulate_fefo([], [DailyDemand("A", "M", 0, 2), DailyDemand("A", "M", 0, 3)], horizon_days=1)


def test_transfer_dispatched_before_horizon_end_is_reported_in_transit():
    from medsupply.models import Shipment
    shipment = Shipment("S", "B1", "M", "A", "B", 4, 0, 5, 10)
    result = simulate_fefo([Batch("B1", "A", "M", 4, 10)], [], horizon_days=2, shipments=[shipment])
    assert result.shipments_in_transit_at_horizon == (shipment,)
    assert result.quantity_in_transit_at_horizon == 4



def test_projected_waste_rejects_incomplete_demand_and_truncates_extra_days():
    import pytest
    from medsupply.fefo import project_expiry_waste
    batches = [Batch("b", "A", "M", 100, 40)]
    short = [DailyDemand("A", "M", d, 1) for d in range(30)]
    with pytest.raises(ValueError, match="does not cover replay day"):
        project_expiry_waste(batches, short)
    full_plus = [DailyDemand("A", "M", d, 1) for d in range(50)]
    result = project_expiry_waste(batches, full_plus)
    assert result[0].expired_quantity == 60


def test_projected_waste_accepts_shipments_and_reports_each_expired_lot():
    from medsupply.fefo import project_expiry_waste
    from medsupply.models import Shipment
    batches = [Batch("b", "A", "M", 10, 4)]
    shipments = [Shipment("s", "b", "M", "A", "B", 4, 0, 1, 4)]
    demand = [DailyDemand(f, "M", d, 0) for f in ("A", "B") for d in range(4)]
    result = project_expiry_waste(batches, demand, shipments=shipments)
    by_pair = {(x.facility_id, x.batch_id): x.expired_quantity for x in result}
    assert by_pair[("A", "b")] == 6
    assert by_pair[("B", "b")] == 4


def test_horizon_boundary_receipt_and_expiry_are_explicit():
    from medsupply.models import Shipment
    # Arrival exactly at horizon remains in transit; arrival on final replay day is received.
    s1 = Shipment("s1", "b", "M", "A", "B", 2, 0, 3, 10)
    r1 = simulate_fefo([Batch("b", "A", "M", 2, 10)], [], horizon_days=3, shipments=[s1])
    assert r1.quantity_in_transit_at_horizon == 2
    s2 = Shipment("s2", "b", "M", "A", "B", 2, 0, 2, 10)
    r2 = simulate_fefo([Batch("b", "A", "M", 2, 10)], [], horizon_days=3, shipments=[s2])
    assert r2.quantity_in_transit_at_horizon == 0
    # Expiry exactly at horizon is unresolved, not expired inside the replay.
    r3 = simulate_fefo([Batch("b", "A", "M", 5, 3)], [], horizon_days=3)
    assert r3.total_expired == 0
    assert r3.unresolved_batches[0].quantity == 5


def test_fefo_lexical_batch_id_tie_break_is_input_order_independent():
    batches = [Batch("z", "A", "M", 2, 5), Batch("a", "A", "M", 2, 5)]
    demand = [DailyDemand("A", "M", 0, 1)]
    r1 = simulate_fefo(batches, demand, horizon_days=1)
    r2 = simulate_fefo(reversed(batches), demand, horizon_days=1)
    consumed1 = {(x.batch_id, x.consumed_quantity) for x in r1.batch_daily}
    consumed2 = {(x.batch_id, x.consumed_quantity) for x in r2.batch_daily}
    assert consumed1 == consumed2
    assert ("a", 1) in consumed1


def test_shipment_not_dispatched_by_horizon_is_reported():
    from medsupply.models import Shipment
    sh = Shipment("future", "b", "M", "A", "B", 5, 3, 1, 20)
    result = simulate_fefo([Batch("b", "A", "M", 5, 20)], [], horizon_days=3, shipments=[sh])
    assert result.shipments_not_dispatched_by_horizon == (sh,)
    assert result.quantity_in_transit_at_horizon == 0


def test_arrival_at_horizon_is_reported_as_pipeline():
    from medsupply.models import Arrival
    arrival = Arrival("po", "A", "M", 5, 3, 20)
    result = simulate_fefo([], [], horizon_days=3, arrivals=[arrival])
    assert result.pipeline_beyond_horizon == (arrival,)


def test_transfer_receipt_on_last_simulated_day_is_received_before_demand():
    from medsupply.models import Shipment
    sh = Shipment("last", "b", "M", "A", "B", 5, 0, 2, 10)
    result = simulate_fefo([Batch("b", "A", "M", 5, 10)],
                           [DailyDemand("B", "M", 2, 3)],
                           horizon_days=3, shipments=[sh])
    row = next(x for x in result.daily if x.facility_id == "B" and x.day == 2)
    assert row.served == 3
    assert row.on_hand == 2


def test_projected_waste_requires_coverage_or_explicit_zero_padding():
    import pytest
    from medsupply.fefo import project_expiry_waste
    b = [Batch("b", "A", "M", 100, 40)]
    short = [DailyDemand("A", "M", d, 1) for d in range(30)]
    with pytest.raises(ValueError, match="does not cover"):
        project_expiry_waste(b, short)
    projected = project_expiry_waste(b, short, pad="zero")
    assert projected[0].expired_quantity == 70


def test_projected_waste_coverage_is_pair_specific_and_counts_late_expired_arrival():
    from medsupply.fefo import project_expiry_waste
    from medsupply.models import Arrival
    demand = [DailyDemand("A", "M", d, 0) for d in range(11)]
    result = project_expiry_waste(
        [Batch("b", "A", "M", 5, 10)], demand,
        arrivals=[Arrival("late", "B", "M", 7, 50, 20)], pad="zero",
    )
    assert {x.batch_id: x.expired_quantity for x in result} == {"b": 5, "late": 7}


def test_monte_carlo_replay_can_skip_batch_ledger():
    result = simulate_fefo([Batch("b", "A", "M", 5, 1)],
                           [DailyDemand("A", "M", 0, 1)],
                           horizon_days=2, record_ledger=False)
    assert result.batch_daily == ()
    assert result.total_served == 1
    assert result.total_expired == 4


def test_shipment_guards_overdispatch_identity_and_arrival_collision():
    import pytest
    from medsupply.models import Arrival, Shipment
    with pytest.raises(ValueError, match="exceeds source batch stock"):
        simulate_fefo([Batch("lot-A", "A", "M", 5, 10)], [], horizon_days=2,
                      shipments=[Shipment("S", "lot-A", "M", "A", "B", 6, 0, 1, 10)])
    with pytest.raises(ValueError, match="expiry conflicts"):
        simulate_fefo([Batch("lot-A", "A", "M", 5, 10)], [], horizon_days=2,
                      shipments=[Shipment("S", "lot-A", "M", "A", "B", 1, 0, 1, 11)])
    with pytest.raises(ValueError, match="arrival_id values must not overlap"):
        simulate_fefo([Batch("lot-A", "A", "M", 5, 10)], [], horizon_days=2,
                      arrivals=[Arrival("lot-A", "B", "M", 2, 0, 10)])


def test_same_day_forwarding_is_not_available_under_dispatch_before_receipt():
    import pytest
    from medsupply.models import Shipment
    with pytest.raises(ValueError, match="references unavailable batch"):
        simulate_fefo([Batch("lot-A", "A", "M", 5, 20)], [], horizon_days=4,
                      shipments=[Shipment("S1", "lot-A", "M", "A", "B", 5, 0, 1, 20),
                                 Shipment("S2", "lot-A", "M", "B", "C", 5, 1, 1, 20)])


def test_projected_waste_does_not_require_coverage_for_zero_or_already_expired_lots():
    from medsupply.fefo import project_expiry_waste
    from medsupply.models import Arrival
    result = project_expiry_waste(
        [Batch("empty", "A", "M", 0, 3)], [],
        arrivals=[Arrival("expired-late", "B", "M", 7, 50, 20)],
    )
    assert [(x.batch_id,x.expired_quantity) for x in result] == [("expired-late",7)]

def test_expired_on_arrival_is_not_double_counted_when_inside_replay():
    from medsupply.fefo import project_expiry_waste
    from medsupply.models import Arrival
    result = project_expiry_waste([], [], arrivals=[Arrival('a','f','m',5,0,0)])
    assert sum(x.expired_quantity for x in result) == 5


def test_storage_capacity_is_enforced_at_peak_pre_demand_inventory():
    from medsupply.models import Batch, DailyDemand, Arrival
    from medsupply.fefo import simulate_fefo
    import pytest
    # One unit already occupies the only slot; a same-day receipt would overflow
    # before demand consumes stock, even if closing inventory would fit.
    with pytest.raises(ValueError, match='storage_capacity_exceeded'):
        simulate_fefo(
            [Batch('b1', 'f1', 'm1', 1, 10)],
            [DailyDemand('f1', 'm1', 0, 1)],
            horizon_days=1,
            arrivals=[Arrival('a1', 'f1', 'm1', 1, 0, 10)],
            storage_capacity_by_facility={'f1': 1},
        )
