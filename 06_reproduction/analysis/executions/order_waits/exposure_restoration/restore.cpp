#include <array>
#include <cassert>
#include <cmath>
#include <unordered_set>
#include <limits>
void analyse(int,int,int,bool);
#define JW_CPU_ONLY
#include "../timing/shared.h"
#include <iostream>
#include <set>
using namespace std;
using I=int64_t;
struct Leg { I pos,tx,q; int x,y,kind,rank; bool member,exact; };
struct Query { Leg *fill; int rule,any=0,all=255; };
using List=vector<Leg*>;
struct Group { List known; bool gap[3]={}; };
map<pair<int,int>,Group> edges;
map<int,set<int>> nexts,prevs;
map<I,Leg> legs;
map<I,vector<Query>> tests;
map<uint64_t,int> ids;
int wid(uint64_t a){return ids.emplace(a,ids.size()).first->second;}
void index_leg(Leg& a){
    if (!a.member || a.x==a.y) return;
    auto& g=edges[{a.x,a.y}];
    nexts[a.x].insert(a.y); prevs[a.y].insert(a.x);
    if(a.q) g.known.push_back(&a);
    else {g.gap[1]=true;g.gap[2]|=a.exact;}
}
bool ordered(Leg* a,Leg* b,Leg* c){
    int x[]={a->x,b->x,c->x},y[]={a->y,b->y,c->y},r[]={a->rank,b->rank,c->rank};
    uint8_t k[]={uint8_t(a->kind),uint8_t(b->kind),uint8_t(c->kind)};
    return is_ordered(F_TRI,3,x,y,k,r);
}
int relation(Leg* p,Leg* a){
    if(!a || (a->pos>>32)!=(p->pos>>32)) return 0;
    if(!p->tx || !a->tx) return 1;
    return a->tx==p->tx?2:0;
}
struct Search{
    Leg* a;
    vector<Query> qs;
    bool gap[3]={};
    I count[3]={};
    void hit(Leg* b,Leg* c,bool exact){
        I lo=min({a->pos,b->pos,c->pos}),hi=max({a->pos,b->pos,c->pos});
        ++count[1];count[2]+=exact;
        analyse(a->rank,b->rank,c->rank,exact);
    }
    void classify(Query& q,Leg* b,Leg* c,I lo,I hi){
        auto p=q.fill;
        int t=p->pos<lo?1:p->pos>hi?4:2;
        int r=max({relation(p,a),relation(p,b),relation(p,c)});
        int bits=t|(r==2?8:r==1?16:32)|(t==2?(r==0?64:r==2?128:0):0);
        q.any|=bits; q.all&=bits;
    }
    void missing(Group& g){
        gap[1]|=g.gap[1]; gap[2]|=g.gap[2];
    }
    template<class F> void range(Group& g,I lo,I hi,F fn){
        auto& v=g.known;
        auto it=lower_bound(v.begin(),v.end(),lo,[](Leg* l,I x){return l->q<x;});
        for(;it!=v.end() && (*it)->q<=hi;++it) fn(*it);
    }
    void split(Leg* b,Leg* c,Leg* single){
        if(b->q+c->q==single->q) hit(b==a?single:b,c,true);
        else if(!closes_pair(b->q,single->q) && !closes_pair(c->q,single->q))
            hit(b==a?single:b,c,false);
    }
    void singles(Group& back){
        auto v=tol_split(a->q);
        for(auto b:back.known) {
            if(b->q>v.hi/2) break;
            range(back,max(b->q,v.lo-b->q),v.hi-b->q,[&](Leg* c){
                if(b->q<c->q || b->pos<c->pos) split(b,c,a);
            });
        }
    }
    void doubles(Group& front,Group& back){
        for(auto b:front.known) if(b!=a){
            auto v=tol_split(a->q+b->q);
            range(back,v.lo,v.hi,[&](Leg* c){split(a,b,c);});
        }
    }
    void reversals(){
        auto it=edges.find({a->y,a->x});
        if(it==edges.end())return;
        auto& back=it->second;auto& front=edges.at({a->x,a->y});
        missing(back);missing(front);
        auto v=tol_pair(a->q);
        range(back,v.lo,v.hi,[&](Leg* b){hit(b,a,b->q==a->q);});
        singles(back);doubles(front,back);
    }
    void triangle(Group& f,Group& g){
        missing(f); missing(g); auto w=tri_window(a->q);
        range(f,w.lo,w.hi,[&](Leg* b){
            auto v=tol_triangle(a->q,b->q);
            range(g,v.lo,v.hi,[&](Leg* c){if (a->kind==UNK || b->kind==UNK || c->kind==UNK) {
                    gap[1]=true;
                    gap[2]|=a->q==b->q && b->q==c->q;
                } else if(ordered(a,b,c))hit(b,c,a->q==b->q && a->q==c->q);});
        });
    }
    void triangles(){
        auto &u=nexts[a->y],&v=prevs[a->x];
        for(int z:u.size()<v.size()?u:v) if(u.count(z)&&v.count(z))
            triangle(edges.at({a->y,z}),edges.at({z,a->x}));
    }
    void run(){
        if(!a->q){gap[1]=gap[2]=true;return;}
        if(a->x==a->y){hit(a,a,true);return;}
        reversals();triangles();
    }
};


using U=uint64_t;
#pragma pack(push,1)
struct Fill {
    int m,block,idx,ts,summary;
    U a,b,h,k; I q; double p,usd;
    uint8_t buy,yes,comp,circ,exact;
    bool up()const{return buy==yes;}
    double price()const{return yes?p:1-p;}
    int tick()const{return lround(price()*1000000);}
    I key()const{return (I(block)<<32)+idx;}
};
struct Slot {int m,end,prev,width,cat,jump,paired;double p,pre,usd;};
struct Record {
    int m,op,last,span,flags,cat,pattern,changes;
    I shares,own,group,orderq,external,midq,unrelatedq;
    double volume,midusd,unrelatedusd,priorusd,laterusd,extpriorusd,extlaterusd;
    int dp,dlast,distance,priorGap,orderids[6];
};
#pragma pack(pop)
vector<Fill> F;
vector<Slot> slots;
unordered_map<U,int> orderid;
vector<vector<int>> hits;
vector<int> maker,taker,slotid,stamp,used;
unordered_map<I,int> outside;
vector<double> dollars;
vector<I> quantity;
vector<unsigned char> covered;
int seq=0,threshold;
FILE *out;
using Wallets=array<U,3>;
struct Tape {
    I q=0;double usd=0;int lo=1000001,hi=-1,ask=-1,bid=1000001;
    void add(const Fill& f){
        q+=f.q;usd+=f.usd;
        lo=min(lo,f.tick());hi=max(hi,f.tick());
        if(f.up())bid=min(bid,f.tick());else ask=max(ask,f.tick());
    }
    void merge(const Tape& r){
        q+=r.q;usd+=r.usd;lo=min(lo,r.lo);hi=max(hi,r.hi);
        bid=min(bid,r.bid);ask=max(ask,r.ask);
    }
};
bool inside(const Wallets& w,U a){return w[0]==a||w[1]==a||w[2]==a;}
bool independent(const Wallets& w,int i){return !inside(w,F[i].a)&&!inside(w,F[i].b);}
struct Context {
    Wallets w;vector<Tape> tree;size_t work=0;
    void init(){
        int n=F.size();tree.resize(2*n);
        for(int i=0;i<n;++i)if(independent(w,i))tree[i+n].add(F[i]);
        for(int j=n-1;j>0;--j){tree[j]=tree[j*2];tree[j].merge(tree[j*2+1]);}
    }
    Tape query(int l,int r){
        Tape v;
        for(l+=F.size(),r+=F.size();l<r;l/=2,r/=2){
            if(l&1)v.merge(tree[l++]);
            if(r&1)v.merge(tree[--r]);
        }
        return v;
    }
    Tape range(int l,int r){
        if(r<=l)return {};
        if(tree.empty() && (work+=r-l)>F.size())init();
        if(!tree.empty())return query(l,r);
        Tape v;for(int i=l;i<r;++i)if(independent(w,i))v.add(F[i]);return v;
    }
};
Context ctx;
struct Cycle {
    int i[3],n; Wallets w;Record r{};
    I delta[3]={};int first,last;
    void wallet(U a){
        for(auto& x:w)if(!x||x==a){x=a;return;}
        fail("more than three participants");
    }
    void add(int j){
        auto& f=F[j];wallet(f.a);wallet(f.b);
        r.shares+=f.q;r.volume+=f.usd;covered[j]|=(r.flags&1)?3:1;
    }
    void setup(int a,int b,int c,bool exact){
        i[0]=a;i[1]=b;i[2]=c;sort(i,i+3);n=unique(i,i+3)-i;
        first=i[0];last=i[n-1];r.flags=exact;w={};
        for(int j=0;j<n;++j)add(i[j]);
        r.pattern=n==3&&w[2]?4:n;sort(w.begin(),w.end());
        if(ctx.w!=w){ctx=Context();ctx.w=w;}
    }
    void move(U a,I q){
        for(int j=0;j<3;++j)if(w[j]==a)delta[j]+=q;
    }
    void execution(int j){
        if(stamp[j]==seq)return;
        stamp[j]=seq;auto& f=F[j];I d=f.up()?f.q:-f.q;
        move(f.a,d);move(f.b,-d);r.orderq+=f.q;
        if(!inside(w,f.a)||!inside(w,f.b))external(j);
    }
    void external(int j){
        auto& f=F[j];r.external+=f.q;
        auto it=outside.find(f.key());if(it!=outside.end())r.flags|=it->second<<5;
        if(first<j&&j<last)r.flags|=128;
    }
    void orders(){
        ++seq;
        for(int j=0;j<n;++j){r.orderids[2*j]=maker[i[j]];r.orderids[2*j+1]=taker[i[j]];}
        sort(r.orderids,r.orderids+6);
        for(int k: r.orderids)if(k && used[k]!=seq){used[k]=seq;for(int j:hits[k])execution(j);}
        canonical();
    }
    void canonical(){
        auto end=unique(r.orderids,r.orderids+6);fill(end,r.orderids+6,0);
        sort(r.orderids,r.orderids+6);
        r.own=max({abs(delta[0]),abs(delta[1]),abs(delta[2])});
        r.group=abs(delta[0]+delta[1]+delta[2]);
        assert(r.group<=r.external && r.orderq>=r.shares);
    }
    void range(){
        auto v=ctx.range(first+1,last);
        r.unrelatedq=v.q;r.unrelatedusd=v.usd;
        r.midq=quantity[last+1]-quantity[first]-r.shares;
        r.midusd=dollars[last+1]-dollars[first]-r.volume;
        if(!r.midq)r.midusd=0;
        if(v.q) prices(v);
    }
    void prices(const Tape& v){
        int p=F[first].tick();
        r.distance=max({v.lo-p,p-v.hi,0});
        if(F[first].up()?v.bid<=p:v.ask>=p)r.flags|=2;
        for(int j=0;j<n;++j)if(F[i[j]].up()?v.bid<=F[i[j]].tick():v.ask>=F[i[j]].tick())r.flags|=4;
    }
    void before(){
        auto& s=slots[slotid[first]];int j=first-1;
        r.dp=r.dlast=INT32_MIN;r.priorGap=s.prev?s.end-s.prev:-1;
        if(s.pre>=0)r.dp=F[first].tick()-lround(s.pre*1000000);
        while(j>=0&&!independent(w,j))--j;
        if(j>=0)r.dlast=F[first].tick()-F[j].tick();
    }
};

vector<int> starts,stops;
vector<double> weight,weighted;
vector<int> touches;
I processed=0,returns=0,unseen=0,exactMiss=0;
int width;
void adjacent(Cycle& c,int j,bool prior){
    int k=j+(prior?-1:1);
    auto& gross=prior?c.r.priorusd:c.r.laterusd;
    auto& ext=prior?c.r.extpriorusd:c.r.extlaterusd;
    int end=slots[j].end+(prior?-width:width);
    if(end-width<1791158401||end>1795824000){gross=ext=-1;return;}
    if(k<0||k>=int(slots.size())||slots[k].end!=end)return;
    gross=slots[k].usd;ext=starts[k]<0?0:ctx.range(starts[k],stops[k]).usd;
}
double without(const Cycle& c,int j){
    double left=weight[j],d=weighted[j];
    for(int k=0;k<c.n;k++)if(slotid[c.i[k]]==j){
        auto& f=F[c.i[k]];left-=f.usd;d-=f.usd*f.price();
    }
    return left<0.005?-1:d/left;
}
int reclass(const Cycle& c,int j){
    if(j==0 || slots[j-1].end!=slots[j].prev || slots[j-1].end-width<1791158401)return 16;
    for(int a:{j-1,j})if(weight[a]<=0||abs(weighted[a]/weight[a]-slots[a].p)>0.000001)return 16;
    double x=without(c,j-1),y=without(c,j);
    if(x<0||y<0)return 8;
    if(abs(y-x)<threshold/100.0-0.000001)return 2;
    return (y-x)*(slots[j].p-slots[j].pre)>0?1:4;
}
void slotEffects(Cycle& c,int j){
    if(slots[j].paired)c.r.flags|=(slots[j].jump?256:512);
    if(!slots[j].jump)return;
    c.r.flags|=8;
    c.r.changes|=reclass(c,j);
}
void finish(Cycle& c){
    auto& r=c.r;auto& a=F[c.first];auto& b=F[c.last];
    r.op=c.first;r.last=c.last;r.m=a.m;r.span=b.ts-a.ts;r.cat=slots[slotid[c.first]].cat;
    if(a.block==b.block && a.summary==b.summary)r.flags|=16;
    adjacent(c,slotid[c.first],true);adjacent(c,slotid[c.last],false);
    for(int j=0;j<c.n;j++)slotEffects(c,slotid[c.i[j]]);
}
void analyse(int a,int b,int c,bool exact){
    if(a>b||a>c)return;
    Cycle ret;ret.setup(a,b,c,exact);
    ret.orders();ret.range();ret.before();finish(ret);
    if(fwrite(&ret.r,sizeof(Record),1,out)!=1)fail("write");
    ++returns;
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
    FILE* ext=fopen("extra.bin","rb");out=fopen("cycles.bin","wb");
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


