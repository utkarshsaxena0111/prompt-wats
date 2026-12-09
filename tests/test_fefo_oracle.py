"""Independent token-level reference model for FEFO differential testing."""
from __future__ import annotations

import random
from collections import defaultdict

from medsupply.fefo import simulate_fefo
from medsupply.models import Arrival, Batch, DailyDemand


def token_oracle(batches, arrivals, demand, horizon):
    keys = {(b.facility_id, b.medicine_id) for b in batches}
    keys |= {(a.facility_id, a.medicine_id) for a in arrivals if a.arrival_day < horizon}
    keys |= {(d.facility_id, d.medicine_id) for d in demand}
    out = {}
    for facility, medicine in keys:
        tokens = []
        for b in batches:
            if (b.facility_id, b.medicine_id) == (facility, medicine):
                tokens.extend([(b.expiry_day, b.batch_id)] * b.quantity)
        served = unmet = expired = 0
        end = []
        for day in range(horizon):
            for a in arrivals:
                if (a.facility_id, a.medicine_id, a.arrival_day) == (facility, medicine, day):
                    tokens.extend([(a.expiry_day, a.arrival_id)] * a.quantity)
            alive = [token for token in tokens if token[0] > day]
            expired += len(tokens) - len(alive)
            tokens = sorted(alive)
            req = sum(d.quantity for d in demand if (d.facility_id, d.medicine_id, d.day) == (facility, medicine, day))
            used = min(req, len(tokens))
            tokens = tokens[used:]
            served += used
            unmet += req - used
            end.append(len(tokens))
        out[(facility, medicine)] = (served, unmet, expired, tuple(end))
    return out


def test_fefo_matches_independent_token_oracle_on_3000_random_cases():
    for seed in range(3000):
        rng = random.Random(seed)
        horizon = rng.randint(1, 12)
        batches = [Batch(f"b{i}", "A", "M", rng.randint(0, 9), rng.randint(0, 14)) for i in range(rng.randint(0, 4))]
        arrivals = [Arrival(f"p{i}", "A", "M", rng.randint(0, 9), rng.randint(0, horizon - 1), rng.randint(0, 18)) for i in range(rng.randint(0, 3))]
        demand = [DailyDemand("A", "M", day, rng.randint(0, 6)) for day in range(horizon)]
        actual = simulate_fefo(batches, demand, horizon_days=horizon, arrivals=arrivals)
        expected = token_oracle(batches, arrivals, demand, horizon)[("A", "M")]
        rows = [r for r in actual.daily if (r.facility_id, r.medicine_id) == ("A", "M")]
        observed = (sum(r.served for r in rows), sum(r.unmet for r in rows), actual.total_expired,
                    tuple(r.on_hand for r in rows))
        assert observed == expected, f"seed={seed}: {observed} != {expected}"
