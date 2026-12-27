"""Audit the archived comparisons and release tables. No network access is required."""
import csv
from pathlib import Path
from math import isclose

root=Path(__file__).resolve().parents[1]
a=root/'04_additional_analyses'
net=root/'03_circular_trading/tables'
def read(path):
    with path.open(encoding="utf-8-sig",newline="") as src:
        return list(csv.DictReader(src))
def row(path,**filters):
    data=[r for r in read(path) if all(r[k]==str(v) for k,v in filters.items())]
    assert len(data)==1,(path,filters,len(data))
    return data[0]
def check(label,actual,expected):
    assert all(isclose(float(x),float(y),abs_tol=1e-6) for x,y in zip(actual,expected,strict=True)),(label,actual,expected)
    print(label,expected)

score=a/'scheduled_market_end/table1_scores.csv'
for stage,n,improved in [('All',2720052,2054381),('before',1877142,1326860),('at',121621,109052),('after',721289,618469)]:
    result=row(score,category='All',timing=stage)
    check('Forecasts '+stage,[result['jumps'],result['improved']],[n,improved])
result=row(score,category='Politics & elections',timing='All')
check('Politics and elections',[result['jumps'],result['improved']],[102559,62480])
nearest=row(net/'matched.csv',category='All',participants='all_market_participants',rule='tol1pct',design='nearest_in_market')
check('Nearest control',[nearest[k] for k in ('pairs','jump_flagged','control_flagged','difference_pp')],[2598032,828007,784652,1.6687631253])
matched=row(a/'slot_activity/circular_by_trades.csv',category='All',comparison='same_market_same_trades',trades_in_slot='all')
check('Trade count bands',[matched[k] for k in ('jumps','jumps_without_match','gap_points')],[2238701,481346,3.124645743])
for direction,n,improved in [('worsened',142408,126195),('improved',100974,86225),('unchanged',8199,5908)]:
    replay=row(net/'preceding/effect_direction.csv',category='All',rule='tol1pct',effect_on_pre_price=direction)
    check(direction,[replay['jumps'],replay['improved']],[n,improved])
for status,n in [('survives',236535),('below_threshold',14956),('reversed',90)]:
    replay=row(net/'preceding/replay_outcomes.csv',category='All',rule='tol1pct',
        endpoint_group='preceding_only',reference='same_slot',replay_status=status)
    check(status,[replay['jumps']],[n])
returns=a/'buyer_returns/tables'
during=row(returns/'more_options_jump_slot.csv',option=6)
after=row(returns/'more_options_after.csv',option=6)
change=row(returns/'first_in_next_slot_change.csv',option=6)
check('Common jumps',[during['jumps'],after['jumps'],change['jumps']],[340190]*3)
check('Paired gain',[float(after['mean'])-float(during['mean'])],[change['mean']])
for delay,mean in [(0,-2.84),(60,-2.81),(3600,-2.17),(86400,-0.83)]:
    fixed=row(returns/'same_jumps.csv',adjacent='true',option='3 fixed times',moment=delay)
    check('Delay '+str(delay),[fixed['jumps'],round(float(fixed['mean']),2)],[55853,mean])
rebates=a/'supplement/market_makers/comparison/tables/rebates_common_pairs.csv'
r=row(rebates,category='all',criterion='1pct',size='all',characteristic='rebate_prior_1')
check('Daily rebate and prior two-sided activity',[round(float(r['difference_pp']),2)],[3.84])
settings=read(a/'width_sensitivity/widths.csv')
assert len(settings)==27
for d,widths,thresholds in [(0,[900,1800,3600],[12,17,22]),(5,[1,5,15],[11,16,21]),(15,[30,60,120],[14,19,24])]:
    group=[r for r in settings if int(r['duration'])==d]
    assert {(int(r['width']),int(r['threshold'])) for r in group}=={(w,t) for w in widths for t in thresholds}
    assert all(float(r['brier_change'])<0 for r in group)
    assert all((float(r['first_cents'])<0)==(d==0) for r in group)
selected=[r for r in settings if (r['duration'],r['width'],r['threshold']) in
          {('0','1800','17'),('5','5','16'),('15','60','19')}]
for k,n,mean in [('improved_pct',2720052,75.5272693316),('brier_change',2720052,-0.10668724146),
                 ('first_cents',749929,-0.15124785893),('next_cents',432048,0.026701253796)]:
    size=sum(int(r['n_'+k]) for r in selected)
    estimate=sum(int(r['n_'+k])*float(r[k]) for r in selected)/size
    check('Selected rules '+k,[size,estimate],[n,mean])
print("All archived comparisons passed.")
