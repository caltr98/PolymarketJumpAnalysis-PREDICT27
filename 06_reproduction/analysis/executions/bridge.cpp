// Same sample as test A, including its order of settlement. Same assignments as C.
#include "fast_shuffle.h"
constexpr int D=99;
constexpr U seed=20261225;
struct Count {I n=0,same=0,both=0,prior=0,repeat[D]={};};
struct Stats {
    I n=0,multi=0,mobile=0,draws=0,moved[D]={};
    Count cell[5][3][4][2][3]={}; // category, jump, size, observed dust involvement, movable legs
};
struct Recent {int first=-1,second=-1;};
struct Pair {int i,j;Count* dst=nullptr;bool prior=false,both=false;};
struct Work {
    Market m;
    vector<Pair> pairs;
    vector<int> last,choices,participation;
    vector<char> mobile;
    vector<array<Recent,2>> hit;
    Work(const Fill* f,int n):m(f,n),last(n,-1),choices(m.maker),participation(m.wallet.size()),mobile(n),hit(m.wallet.size()){}
    const Fill& f(int i)const{return m.f[i];}
    void find(){
        vector<int> v(m.n);iota(v.begin(),v.end(),0);
        sort(v.begin(),v.end(),[&](int a,int b){return tie(m.taker[a],f(a).q,a)<tie(m.taker[b],f(b).q,b);});
        for(int k=1;k<m.n;k++)if(m.taker[v[k]]==m.taker[v[k-1]] && f(v[k]).q==f(v[k-1]).q && f(v[k]).up!=f(v[k-1]).up)last[v[k-1]]=v[k];
        for(int i=0;i<m.n;i++)if(last[i]>=0)pairs.push_back({i,last[i]});
    }
    void note(int i){
        auto& z=hit[m.maker[i]][f(i).up];
        if(z.first<0)z.first=i;
        else if(z.second<0 && m.taker[z.first]!=m.taker[i])z.second=i;
    }
    int when(int i,int u){
        auto z=hit[m.maker[i]][u];
        if(z.first<0)return m.n;
        int k=m.taker[z.first]!=m.taker[i]?z.first:z.second;
        return k<0?m.n:k;
    }
    void sides(){
        for(int i=0;i<m.n;i++)note(i);
        for(auto& p:pairs){
            int k=max(when(p.i,0),when(p.i,1));p.prior=k<p.i;p.both=k<m.n;}
    }
    // A replacement assignment is feasible iff its label differs from the taker
    // and no residual label has more maker occurrences than allowed positions.
    void consider(int pos,int n,int a,int b,bool many,Stats& s){
        int w=m.maker[pos],t=m.taker[pos];
        bool other=many || (a!=t && b!=t);
        mobile[pos]=other && participation[w]!=n;
        s.mobile+=mobile[pos];
    }
    void countset(Shuffler& sh,int lo,int hi,Stats& s){
        int a=m.maker[sh.order[lo]],b=-1;bool many=false;
        for(int j=lo;j<hi;j++){int i=sh.order[j],w=m.maker[i];if(w!=a){many|=b!=-1 && b!=w;b=w;}participation[w]++;participation[m.taker[i]]++;}
        for(int j=lo;j<hi;j++)consider(sh.order[j],hi-lo,a,b,many,s);
        for(int j=lo;j<hi;j++){int i=sh.order[j];participation[m.maker[i]]=participation[m.taker[i]]=0;}
    }
    Count& cell(Pair& p,Stats& s){
        auto& a=f(p.i);auto& b=f(p.j);int size=a.q==20000?0:a.q==5000000?1:a.q==10000000?2:3;
        return s.cell[b.cat-1][b.jump][size][!nodust(a)||!nodust(b)][mobile[p.i]+mobile[p.j]];
    }
    void base(Pair& p,Stats& s){
        auto& c=cell(p,s);p.dst=&c;c.n++;
        bool same=m.maker[p.i]==m.maker[p.j];
        c.same+=same;c.both+=same && p.both;c.prior+=same && p.prior;
    }
    void draw(Shuffler& sh,Rule rule,int d,Stats& s){
        Random r{seed+d+(U(rule+1)<<40)+U(m.f->market)*0xd6e8feb86659fd93ULL};
        sh.draw(choices,r);I count=0; for(int i=0;i<m.n;i++)count+=m.maker[i]!=choices[i];s.moved[d]+=count;
        for(auto& p:pairs)p.dst->repeat[d]+=choices[p.i]==choices[p.j];
    }
    void simulate(Rule rule,Stats& s){
        Shuffler sh(m,rule);s.n+=m.n;s.multi+=sh.movable();fill(mobile.begin(),mobile.end(),false);
        for(auto [lo,hi]:sh.sets)countset(sh,lo,hi,s);
        for(auto& p:pairs)base(p,s);
        for(int d=0;d<D;d++)draw(sh,rule,d,s);
        s.draws+=sh.kept;
    }
    void run(Stats* s){
        find();if(!pairs.empty())sides();
        for(int r=0;r<3;r++)simulate(Rule(r),s[r]);
    }
};
void run(const vector<Fill>& f,vector<Stats>& s){
    auto v=markets(f);
    #pragma omp parallel for schedule(dynamic,8) num_threads(7)
    for(int k=0;k<int(v.size());k++){
        auto [a,b]=v[k];Work(&f[a],b-a).run(&s[3*omp_get_thread_num()]);}
}
void bucket(int i){
    auto path=filename("bridge_full",i);if(fs::exists(path))return;
    double start=omp_get_wtime();vector<Stats> out(21);
    run(readbin<Fill>(filename("clean",i)),out);savebin(out,path);
    cout<<i<<" "<<omp_get_wtime()-start<<endl;
}
#ifndef PRIOR_ONLY
int main(){
    fs::create_directories("bridge_full");
    for(int i=0;i<32;i++)bucket(i);
}
#endif

