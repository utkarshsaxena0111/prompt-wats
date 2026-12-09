"""Cross-layer edge cases for identity and validation."""
from dataclasses import replace
import math

import pytest
from medsupply.domain import Plan, ProcurementOrder, MedicineSpec, FacilitySpec, SupplierSpec
from medsupply.validation import validate_plan
from medsupply.forecasting import ForecastResult, DemandProfile
from medsupply.generator import SyntheticScenario, Facility, Supplier
from medsupply.models import Batch, Arrival, DailyDemand
from medsupply.planning import plan_milp, evaluate_plan
from medsupply.fefo import simulate_fefo


def test_purchase_cohort_label_cannot_alias_real_inventory():
    # The internal purchase cohort index 0 is deliberately also a real batch label.
    f, m = 'A', 'M'
    s = SyntheticScenario((f,), (m,), (Batch('__POLOT_0', f, m, 1, 10),),
        (Arrival('__POLOT_1', f, m, 1, 0, 10),), (),
        (DailyDemand(f,m,0,5), DailyDemand(f,m,1,5)), (),
        (Facility(f,True,100),), (), (Supplier('SUP01',(m,),0,1,1,100,True),),
        2,1,1,'oracle',0,0)
    forecast = {(f,m): ForecastResult('oracle',DemandProfile(1,0,1,5,'smooth'),(5.,5.),(),())}
    plan = plan_milp(s, forecast, budget=100, time_limit=2)
    assert plan.status == 'multiperiod_optimal' and plan.orders
    assert evaluate_plan(s, plan)['unmet_units'] == 0
    renamed = replace(s, batches=(replace(s.batches[0],batch_id='real-lot'),),
                      arrivals=(replace(s.arrivals[0],arrival_id='committed-lot'),))
    other = plan_milp(renamed, forecast, budget=100, time_limit=2)
    assert other == plan


def test_fefo_rejects_invalid_cross_kind_external_identifier():
    # The original FEFO contract disallows overlap of external batch/arrival IDs.
    # Structured *internal* optimizer keys must not silently relax that contract.
    with pytest.raises(ValueError, match='must not overlap'):
        simulate_fefo([Batch('same','A','M',1,10)], [], horizon_days=2,
                      arrivals=[Arrival('same','A','M',1,0,10)])


@pytest.mark.parametrize('cost',[float('nan'),float('inf'),-1])
def test_invalid_order_price(cost):
    plan = Plan(orders=(ProcurementOrder('O','S','F','M',1,0,0,10,cost),))
    issues = validate_plan(plan,batches=(),facilities=(FacilitySpec('F'),),routes=(),
                           medicines=(MedicineSpec('M',1,10),),suppliers=(SupplierSpec('S',('M',),0,1),),
                           horizon_days=2,budget=10)
    assert any(x.code=='supplier_price' for x in issues)


@pytest.mark.parametrize('bad_identifier',['', '  ', None, []])
def test_invalid_action_identifiers_are_reported(bad_identifier):
    order = ProcurementOrder(bad_identifier,'S','F','M',1,0,0,10,1)
    issues = validate_plan(Plan(orders=(order,)), batches=(), facilities=(FacilitySpec('F'),),
                           routes=(), medicines=(MedicineSpec('M',1,10),),
                           suppliers=(SupplierSpec('S',('M',),0,1),), horizon_days=2,budget=10)
    assert any(issue.code == 'invalid_order_identifier' for issue in issues)


@pytest.mark.parametrize('budget',[float('nan'), -1, float('-inf'), None])
def test_invalid_internal_budget(budget):
    issues = validate_plan(Plan(),batches=(),facilities=(),routes=(),medicines=(),
                           suppliers=(),horizon_days=1,budget=budget)
    assert [issue.code for issue in issues] == ['invalid_budget']


def test_projection_isolated_and_consistent():
    from medsupply.store import ScenarioStore
    st=ScenarioStore()
    st.put('s',{'a': {'rows':[{'quantity':7}]},'b': [1,2]})
    a,b=st.read_values('s',('a','rows'),('b',))
    a[0]['quantity']=99; b.append(3)
    assert st.read_values('s',('a','rows'),('b',))==([{'quantity':7}],[1,2])
    assert st.read_values('missing',('a',)) is None
