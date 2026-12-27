from pathlib import Path
src=Path('index.cpp').read_text()
tail=src[src.index('int order(U'):src.index('void run(){')].replace('edge(i);','')
tail+=src[src.index('void reset()'):]
tail=tail.replace('original=fopen("cycles.bin","rb");out=fopen("indices.bin","wb");','original=fopen("cycles.bin","rb");out=fopen("indices.bin","rb");').replace('tape,fr,out','tape,fr,out,original').replace('Fill f;Slot s;', 'initReader();Fill f;Slot s;').replace('run();','processMarket();').replace('<<returns','<<n').replace('return fclose(out);','deliver();return fclose(out);')
Path('driver.inc').write_text(tail)
s=Path('follow.inc').read_text().replace('pairsum[{c.w[j],c.w[(j+1)%3]}]','pairsum[{min(c.w[j],c.w[(j+1)%3]),max(c.w[j],c.w[(j+1)%3])}]')
s=s.replace('++h->uses;', 'auto& sl=slots[slotid[i]];if(sl.paired)panel(36+sl.jump,*h,*h,F[i].tick(),sl.paired);++h->uses;')
s=s.replace('full(c,r,a,b);','if(r.own==0)panel(38,a,b,F[c.first].tick());if(r.group==0)panel(39,a,b,F[c.first].tick());full(c,r,a,b);')
Path('analysis.inc').write_text(s)
