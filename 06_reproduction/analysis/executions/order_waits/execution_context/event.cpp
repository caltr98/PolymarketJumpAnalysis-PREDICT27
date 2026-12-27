#include "base.h"
#include <fstream>
#include <memory>
#include <cstring>
#include <iomanip>
constexpr int W=12;
int secondsW[]={1,2,5,10,30,60},countsW[]={1,5,10,25,50};
string names[]={"1s","2s","5s","10s","30s","60s","1fill","5fills","10fills","25fills","50fills","adjacent"};
struct Obs {
 double usd=0,q=0,value=0;
 int n=0,wallets=0,near=-1,dt=0,same=0,tx=0,direction=0,equal=0,better=0;
 double v()const{return value/q;}
};
struct Profile {Wallets w;Obs pre[W],post[W];int uses=0;};
vector<unique_ptr<Profile>> memo;
unordered_set<U> parties;
int L(int time){return lower_bound(F.begin(),F.end(),time,[](const Fill& f,int t){return f.ts<t;})-F.begin();}
void compatibility(Obs& o,const Fill& f,const Fill& g){
 if(f.up()!=g.up())return;
 int delta=(g.tick()-f.tick())*(f.up()?-1:1);
 o.direction=1;o.equal|=delta==0;o.better|=delta>0;
}
void observe(Obs& o,const Fill& f,const Fill& g){
 if(!o.n){o.near=g.tick();o.dt=abs(f.ts-g.ts);o.same=f.block==g.block;o.tx=o.same&&f.summary==g.summary;}
 parties.insert(g.a);parties.insert(g.b);o.wallets=parties.size();
 ++o.n;o.q+=g.q;o.value+=double(g.q)*g.tick();o.usd+=g.usd;
 compatibility(o,f,g);
}
void window(Obs* a,int j,int d,const Wallets& w){
 parties.clear();Obs o;int s=0,k=0;auto& f=F[j];
 for(int i=j+d;i>=0&&i<int(F.size());i+=d){
   auto& g=F[i];while(s<6&&abs(g.ts-f.ts)>secondsW[s])a[s++]=o;
   if(s==6&&k==5)break;
   if(!independent(w,i))continue;
   observe(o,f,g);if(k<5&&o.n==countsW[k]){a[6+k]=o;++k;}
 }
 while(s<6)a[s++]=o;
 while(k<5){a[6+k]=o;++k;}
}
void adjacentProfile(Obs& o,int j,int d,const Wallets& w){
 auto& s=slots[slotid[j]];int end=s.end+d*s.width,l=L(end-s.width),r=L(end);
 parties.clear();
 for(int i=d>0?l:r-1;i>=l&&i<r;i+=d)if(independent(w,i))observe(o,F[j],F[i]);
}
void build(Profile& v,int j,const Wallets& w){
 v={};v.w=w;window(v.pre,j,-1,w);window(v.post,j,1,w);
 adjacentProfile(v.pre[11],j,-1,w);adjacentProfile(v.post[11],j,1,w);
}
struct Tot {
 double n=0,pre=0,post=0,both=0,move=0,closer=0,tie=0,back=0,stay=0,priorGap=0,afterGap=0,dist=0,signedPre=0,signedAfter=0,signedDist=0;
 double threshold[5]={},within[5]={},toward[5]={};
 void price(double a,double b,int p,double wt){
   double x=abs(p-a),y=abs(b-a),z=abs(b-p);
   both+=wt;priorGap+=wt*x;afterGap+=wt*z;dist+=wt*y;signedPre+=wt*(p-a);signedAfter+=wt*(b-p);signedDist+=wt*(b-a);
   if(x<1e-6)return;
   move+=wt;closer+=wt*(y+1e-6<z);tie+=wt*(abs(y-z)<1e-6);back+=wt*(y<1e-6);stay+=wt*(z<1e-6);
   int t=0;for(int u:{10000,20000,50000,100000,200000}){
     if(x+1e-6>=u){threshold[t]+=wt;within[t]+=wt*(y<=u+1e-6);toward[t]+=wt*(y+1e-6<z);}++t;
   }
 }
 void record(const Obs& a,const Obs& b,int p,double wt,bool vw){
   n+=wt;pre+=wt*(a.n>0);post+=wt*(b.n>0);
   if(a.n&&b.n)price(vw?a.v():a.near,vw?b.v():b.near,p,wt);
 }
};
struct Side {
 double n=0,seen=0,fills=0,usd=0,shares=0,wallets=0,seconds=0,block=0,tx=0,dir=0,equal=0,better=0,compatible=0;
 void add(const Obs& o,double wt){
   n+=wt;if(!o.n)return;
   seen+=wt;fills+=wt*o.n;usd+=wt*o.usd;shares+=wt*o.q/1e6;wallets+=wt*o.wallets;
   seconds+=wt*o.dt;block+=wt*o.same;tx+=wt*o.tx;dir+=wt*o.direction;equal+=wt*o.equal;better+=wt*o.better;compatible+=wt*(o.equal||o.better);
 }
};
Tot t[40][W][2];Side si[40][W][2];
void panel(int id,const Profile& a,const Profile& b,int p,double wt=1){
 for(int k=0;k<W;++k){
   auto &x=a.pre[k],&y=b.post[k];t[id][k][1].record(x,y,p,wt,true);
   t[id][k][0].record(x,y,p,wt,false);
   si[id][k][0].add(x,wt);si[id][k][1].add(y,wt);
 }
}

#include "analysis.inc"
#include "engine.inc"
#include "driver.inc"
