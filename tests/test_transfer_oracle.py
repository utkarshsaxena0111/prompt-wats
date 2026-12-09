"""Independent token-level differential oracle including adaptive transfers."""
import random

from medsupply.fefo import simulate_fefo
from medsupply.models import Arrival, Batch, DailyDemand, Shipment


def _oracle(seed):
    rng = random.Random(seed)
    horizon = rng.randint(2, 14)
    facilities = ["A", "B", "C"]
    medicines = ["M1", "M2"][:rng.randint(1, 2)]
    batches, arrivals = [], []
    for facility in facilities:
        for medicine in medicines:
            for i in range(rng.randint(0, 3)):
                batches.append(Batch(f"b{facility}{medicine}{i}", facility, medicine,
                                     rng.randint(0, 12), rng.randint(0, 16)))
            for i in range(rng.randint(0, 2)):
                day = rng.randint(0, horizon + 2)
                arrivals.append(Arrival(f"p{facility}{medicine}{i}", facility, medicine,
                                         rng.randint(0, 10), day, day + rng.randint(0, 12)))
    demand = [DailyDemand(f, m, d, rng.randint(0, 6))
              for f in facilities for m in medicines for d in range(horizon)]
    demand_map = {(x.facility_id, x.medicine_id, x.day): x.quantity for x in demand}
    tokens = {(f, m): [] for f in facilities for m in medicines}
    for b in batches:
        tokens[(b.facility_id, b.medicine_id)] += [(b.expiry_day, b.batch_id)] * b.quantity
    shipments, inflight = [], []
    expired = served = unmet = 0
    closing = {}
    shipment_number = 0
    for day in range(horizon):
        for a in arrivals:
            if a.arrival_day == day:
                tokens[(a.facility_id, a.medicine_id)] += [(a.expiry_day, a.arrival_id)] * a.quantity
        for key in tokens:
            alive = [x for x in tokens[key] if x[0] > day]
            expired += len(tokens[key]) - len(alive)
            tokens[key] = alive
        for _ in range(rng.randint(0, 3)):
            source = rng.choice(facilities)
            destination = rng.choice([x for x in facilities if x != source])
            medicine = rng.choice(medicines)
            lots = sorted(set(tokens[(source, medicine)]))
            if not lots:
                continue
            expiry_day, batch_id = rng.choice(lots)
            available = sum(x == (expiry_day, batch_id) for x in tokens[(source, medicine)])
            quantity = rng.randint(1, available)
            transit = rng.randint(0, 5)
            if day + transit + 1 > expiry_day:
                continue
            shipment_number += 1
            shipments.append(Shipment(f"S{shipment_number}", batch_id, medicine, source,
                                      destination, quantity, day, transit, expiry_day))
            removed, kept = 0, []
            for token in tokens[(source, medicine)]:
                if token == (expiry_day, batch_id) and removed < quantity:
                    removed += 1
                else:
                    kept.append(token)
            tokens[(source, medicine)] = kept
            inflight.append((day + transit, destination, medicine, expiry_day, batch_id, quantity))
        for item in [x for x in inflight if x[0] == day]:
            _, destination, medicine, expiry_day, batch_id, quantity = item
            tokens[(destination, medicine)] += [(expiry_day, batch_id)] * quantity
        inflight = [x for x in inflight if x[0] != day]
        for facility, medicine in sorted(tokens):
            tokens[(facility, medicine)].sort()
            requested = demand_map[(facility, medicine, day)]
            quantity_served = min(requested, len(tokens[(facility, medicine)]))
            tokens[(facility, medicine)] = tokens[(facility, medicine)][quantity_served:]
            served += quantity_served
            unmet += requested - quantity_served
            closing[(facility, medicine, day)] = len(tokens[(facility, medicine)])
    return batches, arrivals, demand, shipments, horizon, served, unmet, expired, closing, inflight


def test_adaptive_transfer_token_oracle_4000_seeds():
    total_shipments = 0
    for seed in range(4000):
        batches, arrivals, demand, shipments, horizon, served, unmet, expired, closing, inflight = _oracle(seed)
        result = simulate_fefo(batches, demand, horizon_days=horizon,
                               arrivals=arrivals, shipments=shipments)
        total_shipments += len(shipments)
        assert (result.total_served, result.total_unmet, result.total_expired) == (served, unmet, expired), seed
        assert all(closing[(x.facility_id, x.medicine_id, x.day)] == x.on_hand
                   for x in result.daily), seed
        transit_quantity = sum(x[-1] for x in inflight)
        final_quantity = sum(x.on_hand for x in result.daily if x.day == horizon - 1)
        initial = sum(x.quantity for x in batches)
        arrived = sum(x.quantity for x in arrivals if x.arrival_day < horizon)
        assert initial + arrived == (result.total_served + result.total_expired
                                     + final_quantity + result.quantity_in_transit_at_horizon), seed
        assert result.quantity_in_transit_at_horizon == transit_quantity, seed
    assert total_shipments > 10_000
