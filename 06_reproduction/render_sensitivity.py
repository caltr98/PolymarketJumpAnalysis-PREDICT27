from pathlib import Path
import csv
root=Path(__file__).resolve().parents[1]
src=root/'04_additional_analyses'
out=root/'05_paper_results/supplementary_material'
def rows(f):
    with f.open(encoding='utf-8-sig',newline='') as h:
        return list(csv.DictReader(h))
def grid(k):
    return [r for r in rows(src/'sensitivity_analysis'/(k+'_settings_one_change.csv')) if r['setting'] in ('Previous settings','Jump threshold')]
def pct(num):
    return f"{float(num):.2f}"
def number(n):
    return f"{int(n):,}"
def math(v):
    return '$'+str(v)+'$'
body=(out/'additional.tex').read_text(encoding="utf-8")
a=body.index('\n',body.index('Shift (pp)'))+1
b=body.index(r'\bottomrule',a)
acc,circ=grid('brier'),grid('circular')
lines=[]
for i in [1,2,0,3,4,5]:
    u,v=acc[i],circ[i]
    assert u['value']==v['value']
    shift=u['value'].split(' ')[0]
    lines.append('&'.join([math(shift) if shift else '0',number(u['jumps']),pct(u['gap']),number(v['jumps']),pct(v['gap'])])+r'\\')
body=body[:a]+'\n'.join(lines)+body[b:]
body=body.replace('Five of 2,720,052 jumps lacked a circular-return classification. Of the 2,720,047 classified jumps, 481,346 had no eligible control in their trade-count band.', 'We could classify 2,720,047 of 2,720,052 jumps. Of these, 481,346 had no eligible control in their trade-count band.')
(out/'additional.tex').write_text(body,encoding='utf-8')
widthfile=src/'width_sensitivity/widths.csv'
if not widthfile.exists():
    print('Waiting for width results')
    raise SystemExit(0)
data=rows(widthfile)
assert len(data)==27 and len({(r['duration'],r['width'],r['threshold']) for r in data})==27
def interval(r,key):
    v=float(r[key]);h=float(r['margin_'+key])
    return math(f"{v:+.2f}")+' ['+math(f'{v-h:.2f}')+', '+math(f'{v+h:.2f}')+']'
header=r"""\clearpage
\section*{Sensitivity to slot width and jump threshold}
For each of three groups, we recompute dollar-weighted prices in three sets of non-overlapping UTC slots. For each width, we compare consecutive occupied slots and apply three absolute price-change thresholds. The general group excludes markets tagged 5m or 15m. The latter tag also covers gold, silver, oil and natural gas contracts. Changing the width also changes the time at which the jump can first be identified.

\begin{table}[!ht]\centering\scriptsize
\caption{Forecasts and gross gains across 27 settings. Bold rows use the paper's rules. Each gain prices one share at the first qualifying purchase at or after an adjacent jump's close. Brackets give 95\% intervals clustered by market.}
\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}rrrrrrr@{}}\toprule
Width (s)&Cutoff (pp)&Jumps&Improved (\%)&Mean $\Delta B$&Entries&Gain (cents)\\\midrule"""
panel=[header]
for d,group,w,t in [(0,'General markets',1800,17),(5,'Five-minute markets',5,16),(15,'Fifteen-minute markets',60,19)]:
    group_rows=[r for r in data if int(r['duration'])==d]
    assert len(group_rows)==9
    panel.append(r'\multicolumn{7}{@{}l}{\textbf{'+group+r'}}\\')
    for r in group_rows:
        note='\\bfseries ' if (int(r['width']),int(r['threshold']))==(w,t) else ''
        values=[r['width'],r['threshold'],number(r['n_improved_pct']),pct(r['improved_pct']),math(f"{float(r['brier_change']):.4f}"),number(r['n_first_cents']),interval(r,'first_cents')]
        panel.append('&'.join(note+v for v in values)+r'\\')
    panel.append(r'\midrule')
panel[-1]=r'\bottomrule'
panel.append(r"""\end{tabular*}
\end{table}

The improvement rate and mean change use all jumps. The entry calculation uses only adjacent jumps with a later taker purchase of at least one share of the rising token. The delay can exceed a slot. The accompanying data also give gains for entry restricted to the next slot, counts of contributing markets and confidence margins for every outcome. The sets of jumps and purchases can change across rows. In one-second slots the next-slot restriction leaves only one purchase at each of the 11 and 16~pp thresholds and none at 21~pp. The data omit confidence intervals when fewer than two markets contribute.""")
(out/'duration.tex').write_text('\n'.join(panel)+'\n',encoding='utf-8')
path=out/'supplement.tex'
text=path.read_text(encoding='utf-8')
if r'\input{duration}' not in text:
    path.write_text(text.replace(r'\end{document}',r'\input{duration}'+'\n'+r'\end{document}'),encoding='utf-8')
