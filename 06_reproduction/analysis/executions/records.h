#pragma once
#define JW_CPU_ONLY
#include "shared.h"
#include <cstdint>
#include <array>
#include <cassert>
#include <cmath>
#include <filesystem>
#include <iostream>
#include <set>
#include <tuple>
#include <unordered_set>
#include <omp.h>
using namespace std;
namespace fs=std::filesystem;
using U=uint64_t;
using I=int64_t;
using B=uint8_t;
const U dust=6593249047765735458ULL;
constexpr int firstblock=86126080,lastblock=98079014,hashblock=94968833;
#pragma pack(push,1)
struct Fill {
    int market;
    unsigned bl,li;
    int ts,end;
    I finish;
    B cat,kind,up;
    U m,t,tx;
    I sl;
    U oh,th;
    I q,rounded;
    double price;
    B jump,circ,exact,ok,missing;
};
struct Native {unsigned bl,li; I q; B buy,comp;unsigned sl;};
struct Tx {unsigned bl,li; U tx;};
struct Meta {int market,width; I finish;};
#pragma pack(pop)
static_assert(sizeof(Fill)==108 && sizeof(Native)==22 && sizeof(Tx)==16);
template<class T> void append(vector<T>& v,string path){
    auto n=fs::file_size(path),a=v.size();
    assert(n%sizeof(T)==0);v.resize(a+n/sizeof(T));
    ifstream f(path,ios::binary);
    if(!f.read((char*)(v.data()+a),n))fail("read "+path);
}
template<class T> vector<T> readbin(string path){
    vector<T> v;append(v,path);return v;
}
template<class T> void savebin(const vector<T>& v,string path){
    ofstream f(path+".part",ios::binary);
    f.write((char*)v.data(),v.size()*sizeof(T));f.close();
    if(!f)fail("write "+path);
    fs::rename(path+".part",path);
}
inline vector<pair<int,int>> markets(const vector<Fill>& f){
    vector<pair<int,int>> v;
    for(int i=0,n=f.size(),j;i<n;i=j){
        j=i+1;while(j<n && f[i].market==f[j].market)j++;v.push_back({i,j});}
    return v;
}
inline set<int> samplemarkets(){
    set<int> result;int m;ifstream f("sample.txt");
    while(f>>m)result.insert(m);
    assert(result.size()==300);return result;
}
inline string filename(string folder,int i){return folder+"/"+to_string(i)+".bin";}
inline int px(const Fill& f){return int(llround(f.price*1000000.));}
inline int phase(const Fill& f){return f.finish<=0?3:(f.end>f.finish)-(f.end<f.finish)+1;}
inline bool nodust(const Fill& f){return f.m!=dust && f.t!=dust;}

