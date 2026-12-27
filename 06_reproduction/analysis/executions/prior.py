from review import collapse,pops,pd,np
def table(x):
    for name,(sizes,dust) in pops.items():
        w=collapse(x,[sizes,dust])
        for prior,(different,repeat) in enumerate(w):
            yield name,prior,different+repeat,repeat,100*repeat/(repeat+different)
def verify(df):
    ref=pd.read_csv('results/maker_reversals.csv').query("category=='all' and closing_slot=='all' and movable_legs=='all'").drop_duplicates('population')
    for r in ref.itertuples():
        x=df[df.population==r.population]
        assert x.n.sum()==r.n and x.repeat.sum()==r.repeated and x.iloc[1]['repeat']==r.before
if __name__=='__main__':
    data=sum(np.fromfile(f'prior/{i}.bin',dtype='i8').reshape(4,4,2,2,2).sum(0) for i in range(32))
    df=pd.DataFrame(table(data),columns=['population','prior_two_sided','n','repeat','repeat_pct'])
    verify(df)
    print(df.to_string(index=False))
    df.to_csv('results/prior_two_sided.csv',index=False)


