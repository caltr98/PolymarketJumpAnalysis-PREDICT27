// Run from the maker project root. Only paired endpoints are written.
// Other trades in the same market contribute to the prior and retrospective histories.
#include "../../records.h"
#pragma pack(push,1)
struct Endpoint {int m,end;};
struct Observation {
    int m,end,day;
    U wallet,other;
    unsigned bl,li;
    I qty;
    double usd;
    B circ,exact;
    int pre,full,pre_other,full_other;
};
#pragma pack(pop)
struct History {
    int n[2]={};
    unordered_map<U,int> presence;
    void add(U partner,int side){
        int& mask=presence[partner];
        int bit=1<<side;
        if(!(mask&bit))n[side]++;
        mask|=bit;
    }
    int outside(U partner)const{
        auto it=presence.find(partner);
        int mask=it==presence.end()?0:it->second;
        return min(n[0]-(mask&1),n[1]-((mask>>1)&1));
    }
};
using Books=unordered_map<U,History>;
using Wanted=unordered_set<U>;
U key(int m,int t){return U(m)<<32|unsigned(t);}
double price(const Fill& f){
    assert(f.kind<4);
    bool yes=f.kind==T1||(f.kind==MINT && f.up)||(f.kind==MERGE && !f.up);
    return yes?f.price:1.-f.price;
}
void step(Books& book,const Fill& f){
    if(f.m!=f.t)book[f.m].add(f.t,f.up);
}
Observation output(const Fill& f,Books& earlier,Books& total){
    return {f.market,f.end,f.ts/86400,f.m,f.t,f.bl,f.li,f.q,price(f)*double(f.q)/1e6,
            f.circ,f.exact,earlier[f.m].outside(f.t),total[f.m].outside(f.t),
            earlier[f.t].outside(f.m),total[f.t].outside(f.m)};
}
void scan(const Fill* begin,const Fill* end,const Wanted& targets,vector<Observation>& out){
    Books earlier,total;
    for(auto p=begin;p!=end;++p)step(total,*p);
    for(auto p=begin;p!=end;++p){
        if(targets.count(key(p->market,p->end)))out.push_back(output(*p,earlier,total));
        step(earlier,*p);}
}
void analyze(const vector<Fill>& f,const Wanted& targets,vector<vector<Observation>>& out){
    auto rows=markets(f);
    #pragma omp parallel for schedule(dynamic,8) num_threads(4)
    for(int k=0;k<int(rows.size());++k){
        auto [a,b]=rows[k];auto p=f.data();
        if(any_of(p+a,p+b,[&](const Fill& x){return targets.count(key(x.market,x.end));}))scan(p+a,p+b,targets,out[k]);}
}
Wanted load_targets(string name){
    Wanted targets;
    for(auto x:readbin<Endpoint>("comparison/endpoints/"+name+".bin"))targets.insert(key(x.m,x.end));
    return targets;
}
void write_all(string name,vector<vector<Observation>>& batches){
    ofstream s("comparison/"+name+".part",ios::binary);
    for(auto& batch:batches)s.write((char*)batch.data(),batch.size()*sizeof(Observation));
    s.close();
    if(!s)fail(name);
    fs::rename("comparison/"+name+".part","comparison/"+name+".bin");
}
int main(int argc,char** argv){
    string name=argv[1];
    auto f=readbin<Fill>("../counterparty_randomizations/clean/"+name+".bin");
    vector<vector<Observation>> out(markets(f).size());
    analyze(f,load_targets(name),out);
    write_all(name,out);
}
