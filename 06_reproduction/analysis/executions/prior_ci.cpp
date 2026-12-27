// Compare the prior two-sided histories of opening makers on all reversals.
#define PRIOR_ONLY
#include "bridge.cpp"

struct Prior {
    I n[4][2][2][2]={};
    void add(Work& w,const Pair& p){
        auto& a=w.f(p.i);auto& b=w.f(p.j);
        int size=a.q==20000?0:a.q==5000000?1:a.q==10000000?2:3;
        n[size][!nodust(a)||!nodust(b)][p.prior][a.m==b.m]++;
    }
    void market(const Fill* f,int size){
        Work w(f,size);w.find();
        if(w.pairs.empty())return;
        w.sides();
        for(auto& p:w.pairs)add(w,p);
    }
};
void count_prior(const vector<Fill>& f,vector<Prior>& s){
    auto v=markets(f);s.resize(v.size());
    #pragma omp parallel for schedule(dynamic,8) num_threads(7)
    for(int k=0;k<int(v.size());k++){
        auto [a,b]=v[k];s[k].market(&f[a],b-a);}
}
int main(){
    fs::create_directories("prior_ci");
    for(int i=0;i<32;i++)if(!fs::exists(filename("prior_ci",i))){
        vector<Prior> p;count_prior(readbin<Fill>(filename("clean",i)),p);savebin(p,filename("prior_ci",i));cout<<i<<endl;}
    return 0;
}


