FILE* original;
Record current;
bool moreRecords;
void prepare();
void initReader(){
 ifstream exclusions("bad.txt");int m,k;while(exclusions>>m>>k)bad.emplace(m,k);
 assert(!bad.empty());moreRecords=fread(&current,sizeof current,1,original);
 marketOut<<"market,n,observed,moved,closer,back,external,group_ok,individual_ok\n";
}
void emitRate(ostream& o,const Rate& r){
 o<<r.n<<","<<r.usable<<","<<r.moved<<","<<r.closer<<","<<r.back<<","<<r.external<<","<<r.gt<<","<<r.it<<"\n";
}
void processMarket(){
 prepare();int m=F.front().m;mr={};memo.clear();memo.resize(F.size());history.assign(hits.size(),{});excluded.assign(hits.size(),0);
 for(auto i=bad.lower_bound({m,0});i!=bad.end()&&i->first==m;++i)excluded.at(i->second)=1;
 while(moreRecords&&current.m==m){Ctx v;while(n+skips+1>ready){ready=std::filesystem::file_size("indices.bin")/12;if(n+skips+1>ready)sleep(2);}assert(fread(&v,sizeof v,1,out)==1);event(current,v);moreRecords=fread(&current,sizeof current,1,original);}
 for(int k=1;k<int(history.size());k++)if(history[k].one)timeline(k);
 if(mr.n){marketOut<<m<<",";emitRate(marketOut,mr);}processed+=F.size();
}
void deliver(){
 assert(n==33208281&&skips==13&&!moreRecords);
 ofstream pairs("pairs_context.csv");pairs<<"a,b,n,observed,moved,closer,back,external,group_ok,individual_ok\n";
 for(auto& x:pairsum){pairs<<x.first.a<<","<<x.first.b<<",";emitRate(pairs,x.second);}
 ofstream orders("orders_context.csv");orders<<"roles,n,single,seconds,cps,multiple_cp,never,pre,post,same,different,valid,sum_closer,sum_back,shares\n"<<setprecision(16);
 for(int j=1;j<=3;j++){auto& u=os[j];orders<<j<<","<<u.n<<","<<u.single<<","<<u.seconds<<","<<u.cps<<","<<u.outside<<","<<u.never<<","<<u.pre<<","<<u.post<<","<<u.same<<","<<u.different<<","<<u.valid<<","<<u.closer<<","<<u.back<<","<<u.shares<<"\n";}
 ofstream evidence("evidence_context.csv");evidence<<"restored,none,before,between,before_between,after,before_after,between_after,all,same,distinct_tx,never_middle\n";
 for(int i=0;i<4;i++){evidence<<i;for(auto u:actual[i])evidence<<","<<u;evidence<<","<<same[i]<<","<<distinctTx[i]<<","<<neverMid[i]<<"\n";}
 ofstream stats("stats_context.bin",ios::binary);stats.write((char*)t,sizeof t);stats.write((char*)si,sizeof si);
}


