"""Merge additive statistics by market partition. Reused controls count once per pair."""
import sys
import pandas as pd
import numpy as np
from matched_stats import keys,columns,partition,connection,dst
from pathlib import Path

def read(folder,prefix,by):
    parts=[pd.read_csv(folder/f'{prefix}_{i}.csv') for i in range(32)]
    cols=keys+by
    assert all(not x.duplicated(cols).any() for x in parts)
    return pd.concat(parts).groupby(cols,as_index=False).sum(numeric_only=True)

def populations(folder):
    t=read(folder,'pop',['endpoint','group'])
    t['equal_slot_pct']=t.slot_pct_sum/t.known_slots
    for name in ['fills','shares','usd']:
        rates(t,name)
    assert (t.passing_fills<=t.known_fills).all() and (t.known_fills<=t.total_fills).all()
    return t.drop(columns='slot_pct_sum')

def rates(t,name):
    known=t['known_'+name]
    t['coverage_'+name+'_pct']=100*known/t['total_'+name]
    t['pooled_'+name+'_pct']=100*t['passing_'+name]/known
    t['unknown_'+name]=t['total_'+name]-known

def intervals(t):
    g,n=t.markets,t.used
    x=t['sum']/n
    variance=(t.ss-2*x*t.sn+x*x*t.nn).clip(lower=0)
    se=np.sqrt(variance*g/(g-1).where(g>1))/n
    t['gap_pp'],t['low_pp'],t['high_pp']=x,x-1.96*se,x+1.96*se

def gaps(folder):
    t=read(folder,'gap',['contrast'])
    intervals(t)
    t['excluded_population']=t.pairs-t.both_present
    t['excluded_unknown']=t.both_present-t.used
    for name in columns:t[name]=t[name]/t.used
    return t.drop(columns=['sum','nn','sn','ss'])

def supported(t,which):
    u=t[t.contrast==which].drop(columns='contrast').set_index(keys).copy()
    keep=columns if which=='difference' else [n for n in columns if n.startswith(which+'_')]
    return u.drop(columns=list(set(columns)-set(keep))).add_prefix(which+'_')

def contrasts(t):
    wide=pd.concat([supported(t,n) for n in ['jump','control','difference']],axis=1)
    check_arithmetic(wide)
    return wide.reset_index()

def check_arithmetic(t):
    j=t.jump_jump_circular-t.jump_jump_noncircular
    c=t.control_control_circular-t.control_control_noncircular
    d=t.difference_jump_circular-t.difference_jump_noncircular-t.difference_control_circular+t.difference_control_noncircular
    for a,b in [(j,t.jump_gap_pp),(c,t.control_gap_pp),(d,t.difference_gap_pp)]:
        np.testing.assert_allclose(a,b,equal_nan=True,atol=1e-8)

def common(t):
    x=t[t.contrast=='difference'].set_index(keys)[columns+['used','pairs','markets']].copy()
    x['jump_gap_pp']=x.jump_circular-x.jump_noncircular
    x['control_gap_pp']=x.control_circular-x.control_noncircular
    x['difference_pp']=x.jump_gap_pp-x.control_gap_pp
    return x.reset_index()

def export(folder,label):
    t=gaps(folder)
    both=contrasts(t)
    tables={'populations':populations(folder),'comparisons':both,'common_pairs':common(t)}
    for name,x in tables.items():
        x.to_csv(dst/'tables'/f'{label}_{name}.csv',index=False)
    print(label,'complete',len(both),flush=True)

def process(db,folder,paid):
    folder.mkdir(exist_ok=True)
    for i in range(32):
        if not (folder/f'gap_{i}.csv').exists():partition(db,i,paid,folder)

def run(label):
    db=connection()
    if label!='behavior':
        from matched_rebates import join_tables
        join_tables(db)
    folder=dst/'partial'/label
    process(db,folder,label!='behavior')
    export(folder,label)

if __name__=='__main__':run(sys.argv[1])
