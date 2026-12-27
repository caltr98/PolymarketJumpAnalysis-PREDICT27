#include "base.h"

FILE* original;
void analyse(int a,int b,int c,bool exact){
    if(a>b||a>c)return;
    Cycle ret;ret.setup(a,b,c,exact);Record r;
    assert(fread(&r,sizeof r,1,original)==1&&r.m==F[a].m&&r.op==a&&r.last==ret.last&&r.shares==ret.r.shares&&r.pattern==ret.r.pattern&&(r.flags&1)==exact);
    assert(fwrite(ret.i,4,3,out)==3);++returns;
}
int order(U h,int i){
    int id=orderid.emplace(h,orderid.size()+1).first->second;
    if(id==int(hits.size()))hits.emplace_back();
    hits[id].push_back(i);return id;
}
void slotfill(int i,int j){
    auto& f=F[i];auto& s=slots.at(j);
    assert(f.ts>=s.end-width && f.ts<s.end);
    slotid.push_back(j);if(starts[j]<0)starts[j]=i;stops[j]=i+1;
    weight[j]+=f.usd;weighted[j]+=f.price()*f.usd;
}
void edge(int i){
    auto& f=F[i];if(!f.circ)return;
    int x=wid(f.a),y=wid(f.b);if(f.up())swap(x,y);
    int kind=f.comp?(f.buy?2:3):(f.yes?0:1);
    legs.emplace(i,Leg{i,f.summary,f.q,x,y,kind,i,true,bool(f.exact)});
}
void prepare(){
    int n=F.size(),j=0;hits.emplace_back();
    dollars={0};quantity={0};stamp.assign(n,0);covered.assign(n,0);
    width=slots.at(0).width;threshold=width==5?16:width==60?19:17;
    starts.assign(slots.size(),-1);stops=starts;
    weight.assign(slots.size(),0);weighted=weight;
    for(int i=0;i<n;++i){
        auto& f=F[i];assert(f.a&&f.b&&f.q>0&&(!i||F[i-1].key()<f.key()));
        while(j<int(slots.size())&&f.ts>=slots[j].end)++j;
        slotfill(i,j);edge(i);
        maker.push_back(order(f.h,i));taker.push_back(order(f.k,i));
        dollars.push_back(dollars.back()+f.usd);quantity.push_back(quantity.back()+f.q);
    }
    used.assign(hits.size(),0);seq=0;
}
void run(){
    prepare();
    for(auto& l:legs)index_leg(l.second);
    for(auto& e:edges)sort(e.second.known.begin(),e.second.known.end(),[](Leg* a,Leg* b){return a->q<b->q;});
    for(auto& e:edges)for(auto a:e.second.known){Search s{a};s.run();}
    for(auto& l:legs)if(l.second.x==l.second.y){Search s{&l.second};s.run();}
    for(auto& l:legs){
        int i=l.first;unseen+=!covered[i];exactMiss+=F[i].exact&&!(covered[i]&2);
        assert(!(covered[i]&2)||F[i].exact);
    }
    processed+=F.size();
}
void reset(){
    ctx=Context();F.clear();slots.clear();slotid.clear();hits.clear();orderid.clear();
    maker.clear();taker.clear();ids.clear();legs.clear();edges.clear();nexts.clear();prevs.clear();
}
int main(int argc,char** argv){
    FILE* tape=fopen("fills.bin","rb"); FILE* fr=fopen("frame.bin","rb");
    FILE* ext=fopen("extra.bin","rb");original=fopen("cycles.bin","rb");out=fopen("indices.bin","wb");
    assert(tape&&fr&&ext&&out);int fields[3];
    for(auto fd:{tape,fr,out})setvbuf(fd,new char[4194304],_IOFBF,4194304);
    while(fread(fields,12,1,ext))outside[(I(fields[0])<<32)+fields[1]]|=fields[2];
    Fill f;Slot s;bool ok=fread(&f,sizeof(f),1,tape),more=fread(&s,sizeof(s),1,fr);
    int m=0,cnt=0;
    while(ok){
        reset();assert(m<f.m);m=f.m;
        do{F.push_back(f);ok=fread(&f,sizeof(f),1,tape);}while(ok&&f.m==m);
        while(more&&s.m<=m){if(s.m==m)slots.push_back(s);more=fread(&s,sizeof(s),1,fr);}
        run();
        if(++cnt%10000==0)cerr<<m<<" "<<processed<<" "<<returns<<" "<<unseen<<" "<<exactMiss<<endl;
    }
    cerr<<"done "<<cnt<<" "<<processed<<" "<<returns<<" "<<unseen<<" "<<exactMiss<<" bytes "<<sizeof(Record)<<endl;
    return fclose(out);
}


