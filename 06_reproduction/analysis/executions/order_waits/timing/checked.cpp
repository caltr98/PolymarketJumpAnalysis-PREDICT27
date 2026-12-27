#define JW_CPU_ONLY
#include "shared.h"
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
    vector<Query>& qs;
    bool gap[3]={};
    I count[3]={};
    void hit(Leg* b,Leg* c,bool exact){
        I lo=min({a->pos,b->pos,c->pos}),hi=max({a->pos,b->pos,c->pos});
        ++count[1];count[2]+=exact;
        for(auto& q:qs) if(exact || q.rule==1) classify(q,b,c,lo,hi);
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

ifstream tape("legs.txt"),exactFile("exact.txt"),questions("qkey.txt");
ofstream result("checked_answers.txt");
int m,me,mq;
void readLeg(){
    I p,t,q;uint64_t x,y;int k,h;
    if(!(tape>>p>>t>>x>>y>>q>>k>>h)) fail("tape");
    legs.emplace(p,Leg{p,t,q,wid(x),wid(y),k,int(legs.size()),bool(h),false});
}
void readQ(){
    I p,f;int r;
    if(!(questions>>p>>f>>r)) fail("question");
    tests[p].push_back({&legs.at(f),r});
}
void process(I p,vector<Query>& queries){
    Search s{&legs.at(p),queries};
    s.run();
    for(auto &q:queries) result<<p<<' '<<q.fill->pos<<' '<<q.rule<<' '<<s.count[q.rule]<<' '<<s.gap[q.rule]<<' '<<q.any<<' '<<(s.count[q.rule]?q.all:0)<<'\n';
}
void market(){
    for(auto &l:legs)index_leg(l.second);
    for(auto& e:edges) sort(e.second.known.begin(),e.second.known.end(),[](Leg* x,Leg* y){return x->q<y->q;});
    for(auto& t:tests)process(t.first,t.second);
    edges.clear();nexts.clear();prevs.clear();legs.clear();tests.clear();ids.clear();
}
void readMarket(){
    int here=m;
    do{readLeg();}while(tape>>m && here==m);
    while(exactFile && me==here){I p;exactFile>>p;legs.at(p).exact=true;exactFile>>me;}
    while(questions && mq==here){readQ();questions>>mq;}
    market();
}
int main(){
    tape>>m;exactFile>>me;questions>>mq;
    while(tape)readMarket();
    if(questions || exactFile || !result)fail("incomplete");
    cerr<<"finished\n";
}

