"""Standalone figures for the additional checks, from the execution sample."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd,numpy as np
from matplotlib.lines import Line2D
import sys
base=Path(sys.argv[1] if len(sys.argv)>1 else 'results')
ink='#152F46';obs='#006998';sim='#BE5108'
plt.rcParams.update({'font.size':12,'font.family':'DejaVu Sans','pdf.fonttype':42,'axes.spines.top':False,
                     'axes.spines.right':False,'axes.spines.left':False,'axes.edgecolor':'#BAD1D9','text.color':ink,
                     'xtick.color':ink,'ytick.color':ink,'axes.labelcolor':ink})
names=['Side, size and price','Side and size','Side']
def save(fig,title):
    for suffix in ('pdf','png'):fig.savefig(base/(title+'.'+suffix),bbox_inches='tight',pad_inches=.18,dpi=130)
    plt.close(fig)
def label(ax,x,y,color,marker,direction):
    ax.scatter(x,y,s=77,color=color,marker=marker,zorder=3)
    ax.annotate(f'{x:.2f}%',(x,y),xytext=(0,12 if direction==1 else -14),ha='center',va='center',textcoords='offset points',color=color,fontsize=12)
def points(ax,df):
    for y,r in zip([2,1,0],df.itertuples()):
        ax.plot([r.shuffled_pct,r.observed_pct],[y-.05,y+.05],lw=2.1,color='#A6BAC3')
        label(ax,r.observed_pct,y+.05,obs,'o',1)
        label(ax,r.shuffled_pct,y-.05,sim,'s',-1)
def panel(ax,df,side,title):
    points(ax,df[df.movable_legs==side])
    ax.set(yticks=[2,1,0],yticklabels=names,xlim=(0,20.8),ylim=(-.53,2.52),xticks=[0,5,10,15,20])
    ax.tick_params(axis='y',length=0,pad=9)
    ax.grid(axis='x',color='#DEEAED',lw=.8);ax.set_axisbelow(True)
    ax.set_title(title,fontsize=13,loc='left',pad=8,fontweight='bold',color=ink)
def layout(fig):
    legend=[Line2D([],[],marker=m,linestyle='none',color=c,markersize=9,label=t) for m,c,t in [('o',obs,'Observed'),('s',sim,'Mean of 99 shuffles')]]
    fig.legend(handles=legend,frameon=False,loc='upper center',bbox_to_anchor=(.5,1.14),ncol=2)
    fig.supxlabel('Same maker on both legs (% of taker reversals)',y=-.085,fontsize=12)
    fig.subplots_adjust(wspace=.16)
def main():
    df=pd.read_csv(base/'maker_reversals.csv').query("category=='all' and closing_slot=='all' and population=='all'")
    fig,ax=plt.subplots(1,2,figsize=(10.1,3.8),sharey=True)
    layout(fig)
    panel(ax[0],df,'all','All reversals')
    panel(ax[1],df,'both','Both maker assignments can change')
    save(fig,'repeat-makers-shuffled')
main()


