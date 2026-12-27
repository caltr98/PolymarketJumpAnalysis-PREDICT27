from pathlib import Path
import duckdb
base=Path('../exposure_restoration')
src=(base/'restore.cpp').read_text(encoding='utf-8-sig')
prefix=src[:src.index('void analyse(int a,')]
Path('base.h').write_text(prefix)
code="""
FILE* original;
void analyse(int a,int b,int c,bool exact){
    if(a>b||a>c)return;
    Cycle ret;ret.setup(a,b,c,exact);Record r;
    assert(fread(&r,sizeof r,1,original)==1&&r.m==F[a].m&&r.op==a&&r.last==ret.last&&r.shares==ret.r.shares&&r.pattern==ret.r.pattern&&(r.flags&1)==exact);
    assert(fwrite(ret.i,4,3,out)==3);++returns;
}
"""
tail=src[src.index('int order(U h,'):].replace('out=fopen("cycles.bin","wb")','original=fopen("cycles.bin","rb");out=fopen("indices.bin","wb")')
Path('index.cpp').write_text('#include "base.h"\n'+code+tail)
rows=duckdb.sql("select market,unnest(uncertain) from '../exposure_restoration/ambiguous.parquet'").fetchall()
Path.home().joinpath("AppData/Local/Temp/poly_restoration/bad.txt").write_text(''.join(f'{m} {i}\n' for m,i in rows))
