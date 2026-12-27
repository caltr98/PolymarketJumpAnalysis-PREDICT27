struct Rate{
 I n=0,usable=0,moved=0,closer=0,back=0,external=0,gt=0,it=0;
 void add(const Record& r,const Obs& x,const Obs& y,int p,int legs){
  ++n;external+=r.external>0;gt+=r.group*100*legs<=r.shares;it+=r.own*100*legs<=r.shares;
  if(!x.n||!y.n)return;
  ++usable;if(x.near==p)return;
  ++moved;closer+=abs(y.near-x.near)<abs(y.near-p);back+=x.near==y.near;
 }
};
struct Order {
 int first=-1,last=-1,one=0,other=0,never=0,anyBefore=0,anyMid=0,anyAfter=0,sameTx=0,otherTx=0;
 double shares=0;Rate rate;
};
vector<Order> history;
struct OrderSum{I n=0,single=0,seconds=0,cps=0,outside=0,never=0,pre=0,mid=0,post=0,same=0,different=0,valid=0;double closer=0,back=0,shares=0;};
OrderSum os[4];
set<pair<int,int>> bad;
vector<int> excluded;
void summarizeOrder(int k){
 auto& o=history[k];auto& u=os[o.one];++u.n;u.single+=hits[k].size()==1;
 u.seconds+=F[hits[k].back()].ts-F[hits[k].front()].ts;u.cps+=o.other;u.shares+=o.shares;u.outside+=o.other>1;u.never+=o.never;
 u.pre+=o.anyBefore;u.mid+=o.anyMid;u.post+=o.anyAfter;u.same+=o.sameTx;u.different+=o.otherTx;
 if(o.rate.moved){++u.valid;u.closer+=double(o.rate.closer)/o.rate.moved;u.back+=double(o.rate.back)/o.rate.moved;}
}
void timeline(int k){
 auto& o=history[k];parties.clear();
 for(int j:hits[k]){
   auto& f=F[j];parties.insert(maker[j]==k?f.b:f.a);o.shares+=f.q/1e6;
   auto x=outside.find(f.key());if(x!=outside.end()&&(x->second&1))o.never=1;
 }
 o.other=parties.size();summarizeOrder(k);
}
struct Ctx { int idx[3]; };
struct Key{U a,b;bool operator==(const Key& k)const{return a==k.a&&b==k.b;}};
struct Hash{size_t operator()(const Key& k)const{return k.a^(k.b*31);}};
unordered_map<Key,Rate,Hash> pairsum;
ofstream marketOut("markets_context.csv");
I n=0,skips=0,actual[4][8]={},same[4]={},distinctTx[4]={},neverMid[4]={};
bool related(int j,const Cycle& c){
 for(int l=0;l<c.n;l++)if(F[c.i[l]].block==F[j].block&&F[c.i[l]].summary==F[j].summary)return true;
 return false;
}
void classify(int j,const Cycle& c,Order& o,int& bits){
 if(independent(c.w,j)||(inside(c.w,F[j].a)&&inside(c.w,F[j].b)))return;
 if(j<c.first){o.anyBefore=1;bits|=1;return;}
 if(j>c.last){o.anyAfter=1;bits|=4;return;}
 bits|=2;bool st=related(j,c);o.sameTx|=st;o.otherTx|=!st;bits|=st?8:16;
 auto x=outside.find(F[j].key());if(x!=outside.end()&&(x->second&1))bits|=32;
}
void orderVisit(const Record& r,const Cycle& c,Profile& a,Profile& b){
 int bits=0;for(int k:r.orderids)if(k){
  auto& o=history[k];o.rate.add(r,a.pre[6],b.post[6],F[c.first].tick(),c.n);
  for(int j:hits[k])classify(j,c,o,bits);
 }
 assert(bool(bits)==bool(r.external)&&bool(bits&2)==bool(r.flags&128));
 int id=2*(r.group*100*c.n<=r.shares)+(r.own*100*c.n<=r.shares);
 ++actual[id][bits&7];same[id]+=bool(bits&8);distinctTx[id]+=bool(bits&16);neverMid[id]+=bool(bits&32);
}
Profile& leg(int i,const Wallets& w,int which){
 auto& h=memo[i];if(!h)h=make_unique<Profile>();
 if(h->w!=w||!h->uses)build(*h,i,w);
 auto& sl=slots[slotid[i]];if(sl.paired)panel(36+sl.jump,*h,*h,F[i].tick(),sl.paired);++h->uses;history[maker[i]].one|=1;history[taker[i]].one|=2;
 panel(which,*h,*h,F[i].tick());return *h;
}
Rate mr;
void full(Cycle& c,const Record& r,Profile& a,Profile& b){
 int p=F[c.first].tick(),g=r.group*100*c.n<=r.shares,u=r.own*100*c.n<=r.shares;
 int id=4+16*bool(r.flags&8)+8*bool(r.external)+4*g+2*u+bool(r.flags&32);
 panel(id,a,b,p);mr.add(r,a.pre[6],b.post[6],p,c.n);
 if(c.n==3&&r.pattern==4)for(int j=0;j<3;j++)pairsum[{min(c.w[j],c.w[(j+1)%3]),max(c.w[j],c.w[(j+1)%3])}].add(r,a.pre[6],b.post[6],p,c.n);
 else pairsum[{c.w[1],c.w[2]}].add(r,a.pre[6],b.post[6],p,c.n);
}
void event(const Record& r,Ctx& v){
 for(int k:r.orderids)if(excluded[k]){++skips;return;}
 Cycle c;c.setup(v.idx[0],v.idx[1],v.idx[2],r.flags&1);assert(c.last==r.last&&c.first==r.op);++n;
 auto& a=leg(c.first,c.w,0);auto& b=c.n==1?a:leg(c.last,c.w,2);if(c.n==3)leg(c.i[1],c.w,1);
 if(r.own==0)panel(38,a,b,F[c.first].tick());if(r.group==0)panel(39,a,b,F[c.first].tick());full(c,r,a,b);orderVisit(r,c,a,b);
}

#include <filesystem>
#include <unistd.h>
I ready=0;
