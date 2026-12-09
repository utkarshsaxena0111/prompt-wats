from medsupply.generator import generate_scenario
from medsupply.fefo import simulate_fefo


def test_generator_is_reproducible():
    first = generate_scenario(seed=123, facility_count=3, medicine_count=4, horizon_days=14)
    second = generate_scenario(seed=123, facility_count=3, medicine_count=4, horizon_days=14)
    assert first == second


def test_generated_scenario_runs_through_fefo():
    scenario = generate_scenario(seed=7, facility_count=3, medicine_count=4, horizon_days=20)
    result = simulate_fefo(
        scenario.batches,
        scenario.demand,
        horizon_days=scenario.horizon_days,
        arrivals=scenario.arrivals,
        safety_stocks=scenario.safety_stocks,
    )
    assert len(result.daily) == 3 * 4 * 20
    assert result.total_served + result.total_unmet == result.total_demand


def test_many_seeded_scenarios_preserve_accounting():
    for seed in range(100):
        scenario = generate_scenario(
            seed=seed,
            facility_count=1 + seed % 5,
            medicine_count=1 + seed % 6,
            horizon_days=1 + seed % 30,
        )
        result = simulate_fefo(
            scenario.batches,
            scenario.demand,
            horizon_days=scenario.horizon_days,
            arrivals=scenario.arrivals,
            safety_stocks=scenario.safety_stocks,
        )
        assert result.total_served + result.total_unmet == result.total_demand
        assert all(
            row.opening_quantity + row.arrival_quantity
            == row.expired_quantity + row.consumed_quantity + row.closing_quantity
            for row in result.batch_daily
        )


def test_generator_separates_history_from_future_and_is_prefix_stable():
    a = generate_scenario(seed=1, facility_count=2, medicine_count=3, horizon_days=30, history_days=40)
    b = generate_scenario(seed=1, facility_count=2, medicine_count=3, horizon_days=14, history_days=40)
    assert len(a.history) == 2 * 3 * 40
    assert len(a.demand) == 2 * 3 * 30
    assert a.history == b.history
    # Future prefixes are stable when only the horizon is shortened.
    a_prefix = [x for x in a.demand if x.day < 14]
    assert a_prefix == list(b.demand)


def test_named_archetypes_cover_optimizer_edge_cases():
    cases = {
        "surplus-only": (lambda s: sum(b.quantity for b in s.batches) > sum(d.quantity for d in s.demand)),
        "all-short": (lambda s: all(b.quantity == 0 for b in s.batches)),
        "near-expiry": (lambda s: any(b.expiry_day < 10 for b in s.batches)),
        "late-po": (lambda s: any(a.arrival_day >= s.horizon_days for a in s.arrivals)),
        "empty-facility": (lambda s: any(b.quantity == 0 for b in s.batches)),
        "zero-demand": (lambda s: all(d.quantity == 0 for d in s.demand)),
        "day-zero-stockout": (lambda s: any(d.day == 0 and d.quantity > 0 for d in s.demand) and all(b.quantity == 0 for b in s.batches)),
    }
    for name, check in cases.items():
        scenario = generate_scenario(seed=13, facility_count=2, medicine_count=2, horizon_days=10, archetype=name)
        assert check(scenario), name


def test_generator_emits_routes_suppliers_and_facility_constraints():
    scenario = generate_scenario(seed=9, facility_count=3, medicine_count=2)
    assert len(scenario.routes) == 3 * 2
    assert len(scenario.suppliers) >= 1
    assert all(route.transit_days >= 1 and route.vehicle_capacity > 0 for route in scenario.routes)


def test_global_inventory_conservation_across_1000_seeded_scenarios():
    for seed in range(1000):
        scenario = generate_scenario(
            seed=seed, facility_count=1 + seed % 5, medicine_count=1 + seed % 6,
            horizon_days=1 + seed % 40, history_days=30,
        )
        result = simulate_fefo(
            scenario.batches, scenario.demand, horizon_days=scenario.horizon_days,
            arrivals=scenario.arrivals, safety_stocks=scenario.safety_stocks,
        )
        initial = sum(b.quantity for b in scenario.batches)
        arrivals_in_horizon = sum(a.quantity for a in scenario.arrivals if a.arrival_day < scenario.horizon_days)
        final = sum(r.on_hand for r in result.daily if r.day == scenario.horizon_days - 1)
        assert initial + arrivals_in_horizon == (
            result.total_served + result.total_expired + final + result.quantity_in_transit_at_horizon
        ), f"global conservation failed for seed={seed}"


def test_generator_profile_and_lot_variety_are_not_grid_locked():
    scenario = generate_scenario(seed=77, facility_count=5, medicine_count=8, horizon_days=30)
    lots_per_pair = {}
    for batch in scenario.batches:
        lots_per_pair[(batch.facility_id, batch.medicine_id)] = lots_per_pair.get((batch.facility_id, batch.medicine_id), 0) + 1
    assert len(set(lots_per_pair.values())) >= 2
    # Independent pair-local profile sampling should expose a broad combination set.
    combos = set()
    for fi in range(5):
        for mi in range(8):
            pair_batches = [b for b in scenario.batches if b.facility_id == scenario.facilities[fi] and b.medicine_id == scenario.medicines[mi]]
            total_stock = sum(b.quantity for b in pair_batches)
            future = [d.quantity for d in scenario.demand if d.facility_id == scenario.facilities[fi] and d.medicine_id == scenario.medicines[mi]]
            combos.add((len(pair_batches), total_stock > sum(future)))
    assert len(combos) >= 5


def test_archetype_outcomes_match_their_intended_roles():
    from collections import defaultdict
    expectations = {
        "balanced": (0.30, 0.20, 1.0),
        "surplus-only": (0.00, 0.90, 1.0),
        "all-short": (1.00, 0.00, 0.0),
        "day-zero-stockout": (1.00, 0.00, 0.0),
    }
    for archetype, (max_unmet, min_surplus, _) in expectations.items():
        s = generate_scenario(seed=5, archetype=archetype)
        r = simulate_fefo(s.batches, s.demand, horizon_days=s.horizon_days,
                          arrivals=s.arrivals, safety_stocks=s.safety_stocks)
        by_pair = defaultdict(list)
        for row in r.daily:
            by_pair[(row.facility_id, row.medicine_id)].append(row)
        unmet_share = sum(any(x.unmet for x in rows) for rows in by_pair.values()) / len(by_pair)
        surplus_share = sum(rows[-1].on_hand > rows[-1].safety_stock
                            for rows in by_pair.values()) / len(by_pair)
        assert unmet_share <= max_unmet, (archetype, unmet_share)
        assert surplus_share >= min_surplus, (archetype, surplus_share)


def test_shocks_are_present_in_both_windows_and_future_prefix_is_stable():
    import random
    a = generate_scenario(seed=2, facility_count=5, medicine_count=8,
                          horizon_days=30, history_days=40)
    b = generate_scenario(seed=2, facility_count=5, medicine_count=8,
                          horizon_days=14, history_days=40)
    assert [x for x in a.demand if x.day < 14] == list(b.demand)
    def has_spike(values):
        return any(values[i] > 1.7 * max(1, values[i-1], values[i+1])
                   for i in range(1, len(values)-1))
    found_history = found_future = False
    for fi, facility in enumerate(a.facilities):
        for mi, medicine in enumerate(a.medicines):
            if random.Random(f"2:profile:{fi}:{mi}").randrange(4) != 3:
                continue
            hist = [x.quantity for x in a.history if x.facility_id == facility and x.medicine_id == medicine]
            fut = [x.quantity for x in a.demand if x.facility_id == facility and x.medicine_id == medicine]
            found_history |= has_spike(hist)
            found_future |= has_spike(fut)
    assert found_history and found_future


def test_calendar_origin_and_weekday_offset_are_exposed():
    s = generate_scenario(seed=4, history_days=91, horizon_days=10)
    assert s.origin_day == 91
    assert s.weekday_offset == 91 % 7


def test_po_quantities_are_stable_when_horizon_changes():
    a = generate_scenario(seed=1, horizon_days=30)
    b = generate_scenario(seed=1, horizon_days=10)
    pa = {x.arrival_id: x.quantity for x in a.arrivals}
    pb = {x.arrival_id: x.quantity for x in b.arrivals}
    assert pa == pb


def test_balanced_archetype_has_two_sided_stock_ratio_and_seeded_outcome_band():
    from collections import defaultdict
    for seed in range(60):
        s = generate_scenario(seed=seed, archetype="balanced")
        stock = defaultdict(int); demand = defaultdict(int)
        for b in s.batches: stock[(b.facility_id,b.medicine_id)] += b.quantity
        for d in s.demand: demand[(d.facility_id,d.medicine_id)] += d.quantity
        ratios = [stock[k] / max(1,demand[k]) for k in stock]
        assert min(ratios) >= .95 and max(ratios) <= 1.25
        r = simulate_fefo(s.batches,s.demand,horizon_days=s.horizon_days,
                          arrivals=s.arrivals,safety_stocks=s.safety_stocks,record_ledger=False)
        by = defaultdict(list)
        for row in r.daily: by[(row.facility_id,row.medicine_id)].append(row)
        unmet_share = sum(any(x.unmet for x in rows) for rows in by.values())/len(by)
        surplus_share = sum(rows[-1].on_hand > rows[-1].safety_stock for rows in by.values())/len(by)
        assert unmet_share <= .35
        assert surplus_share >= .40


def test_network_constraint_fields_have_variation():
    s = generate_scenario(seed=31,facility_count=8,medicine_count=5)
    assert len({x.transit_days for x in s.routes}) > 1
    assert len({x.transport_cost_per_unit for x in s.routes}) > 1
    assert len({x.vehicle_capacity for x in s.routes}) > 1
    assert len({x.cold_chain_available for x in s.routes}) > 1
    assert len({x.cold_chain_capable for x in s.facility_data}) > 1
    assert len({x.storage_capacity for x in s.facility_data}) > 1
    assert len({x.lead_time_days for x in s.suppliers}) > 1
    assert len({x.minimum_order_quantity for x in s.suppliers}) > 1
    assert len({x.daily_capacity for x in s.suppliers}) > 1
    assert len({x.unit_cost for x in s.suppliers}) > 1
    assert len({x.cold_chain_capable for x in s.suppliers}) > 1
