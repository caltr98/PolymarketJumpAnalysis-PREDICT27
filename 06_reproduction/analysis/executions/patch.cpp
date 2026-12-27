#include "records.h"
struct Aj {int market,end;};
U key(int x,int y){return (U(x)<<32)|unsigned(y);}
template<class T> struct Index{
    vector<T> data;
    vector<int> offsets;
    void index(){
        offsets.assign(lastblock-firstblock+2,0);
        for(auto& x:data)offsets.at(x.bl-firstblock+1)++;
        partial_sum(offsets.begin(),offsets.end(),offsets.begin());
        for(size_t i=1;i<data.size();i++)assert(key(data[i-1].bl,data[i-1].li)<key(data[i].bl,data[i].li));
    }
    const T* get(unsigned bl,unsigned li)const{
        int b=bl-firstblock;
        auto p=data.data()+offsets[b],e=data.data()+offsets[b+1];
        auto a=lower_bound(p,e,li,[](const T& x,unsigned l){return x.li<l;});
        return a!=e && a->li==li?a:nullptr;
    }
};
Index<Native> raw;
Index<Tx> tx;
unordered_set<U> adjacent;
vector<Meta> meta;
void load(){
    raw.data.reserve(660000000);
    for(int b=firstblock;b<=lastblock;b+=250000)append(raw.data,"native/records"+to_string(b)+".bin");
    raw.index();append(tx.data,"native/tx.bin");tx.index();
    for(auto& e:readbin<Aj>("adjacent.bin"))adjacent.insert(key(e.market,e.end));
    meta=readbin<Meta>("meta.bin");
}
struct Counts{
    I n=0,pre=0,absent=0,mismatch=0,invalid=0,kinddiff=0,sldiff=0,missing=0,different=0,rounded_zero=0,no_tx=0,slotoff=0,dir=0,circ=0,exact=0,hashed=0,nt=0,partial=0,dist=0,small=0,self=0,badprice=0,badtime=0,missingend=0;
    void out(int i){
        cout<<i;
        for(auto x:{n,pre,absent,mismatch,invalid,kinddiff,sldiff,missing,different,rounded_zero,no_tx,slotoff,dir,circ,exact,hashed,nt,partial,dist,small,self,badprice,badtime,missingend})cout<<","<<x;
        cout<<endl;
    }
    void add(const Fill& f){
        n++;pre+=f.bl<hashblock;different+=f.q!=f.rounded;rounded_zero+=!f.rounded;no_tx+=!f.tx;
        slotoff+=!f.ok;circ+=f.circ;exact+=f.exact;hashed+=f.bl>=hashblock;nt+=f.th!=0;
        partial+=f.bl>=hashblock && !f.oh;dist+=abs(f.q-f.rounded)>5000;small+=f.q==20000;
        self+=f.m==f.t;badprice+=!isfinite(f.price) || f.price<0 || f.price>1;missingend+=f.finish<=0;
    }
};
void fixkind(Fill& f,const Native& r,Counts& c){
    int k=r.comp==1?(r.buy?2:3):(f.up==r.buy?0:1);
    c.invalid+=r.comp==2;c.kinddiff+=f.kind!=4 && r.comp!=2 && f.kind!=k;
    if(f.kind==4 && r.comp!=2)f.kind=k;
    if(f.up!=r.buy)f.price=1-f.price;
}
void native(Fill& f,const Native& r,Counts& c){
    c.mismatch+=!f.missing && f.q!=r.q;c.sldiff+=f.sl>=0 && f.sl!=r.sl;
    if(f.missing)f.q=r.q;
    f.missing=0;
    fixkind(f,r,c);
}
void missing(Fill& f,Counts& c){
    c.absent++;c.missing+=f.missing;
    if(f.kind==1 || (f.kind==2 && !f.up) || (f.kind==3 && f.up))f.price=1-f.price;
    if(f.kind==4)c.dir++;
}
void patch(Fill& f,Counts& c){
    auto r=raw.get(f.bl,f.li);
    if(r)native(f,*r,c);else missing(f,c);
    if(f.sl>=0){auto h=tx.get(f.bl,f.sl);if(h)f.tx=h->tx;}
    if(f.jump)f.jump=adjacent.count(key(f.market,f.end))?1:2;
    c.add(f);
}
Meta findmeta(int m){
    auto it=lower_bound(meta.begin(),meta.end(),m,[](const Meta& r,int a){return r.market<a;});
    assert(it!=meta.end() && it->market==m);
    return *it;
}
void market(Fill* p,int n,Counts& c){
    Meta m=findmeta(p->market);
    for(int j=0;j<n;j++){
        p[j].finish=m.finish;c.badtime+=j && (p[j].ts<p[j-1].ts || key(p[j].bl,p[j].li)<=key(p[j-1].bl,p[j-1].li));
        patch(p[j],c);}
}
void mergecounts(Counts& a,const Counts& b){
    a.n+=b.n;a.pre+=b.pre;a.absent+=b.absent;a.mismatch+=b.mismatch;a.invalid+=b.invalid;a.kinddiff+=b.kinddiff;a.sldiff+=b.sldiff;a.missing+=b.missing;a.different+=b.different;a.rounded_zero+=b.rounded_zero;a.no_tx+=b.no_tx;a.slotoff+=b.slotoff;
    a.dir+=b.dir;a.circ+=b.circ;a.exact+=b.exact;a.hashed+=b.hashed;a.nt+=b.nt;a.partial+=b.partial;a.dist+=b.dist;a.small+=b.small;a.self+=b.self;a.badprice+=b.badprice;a.badtime+=b.badtime;a.missingend+=b.missingend;
}
Counts repair(vector<Fill>& f){
    auto v=markets(f);Counts c[7]={};
    #pragma omp parallel for schedule(dynamic,32) num_threads(7)
    for(int i=0;i<int(v.size());i++)market(&f[v[i].first],v[i].second-v[i].first,c[omp_get_thread_num()]);
    Counts t;for(int i=0;i<7;i++)mergecounts(t,c[i]);
    return t;
}
void one(int i){
    if(fs::exists(filename("clean",i)))return;
    auto f=readbin<Fill>(filename("input",i));
    auto c=repair(f);c.out(i);
    savebin(f,filename("clean",i));
}
int main(){
    cout<<"bucket,n,pre,absent,qty_mismatch,unknown_match,kind_mismatch,summary_mismatch,missing_qty,rounded_diff,rounded_zero,no_tx,slotdiff,unknown_side,circular,exact,hash_period,th,oh_missing,over_half_cent,small,self,badprice,badtime,missingend"<<endl;
    fs::create_directories("clean");load();
    for(int i=0;i<32;i++)one(i);
}
