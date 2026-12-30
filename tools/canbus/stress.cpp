// Stress test: three can_unit instances on one bus. Time is in 1/1000 of a clock.
// Arguments: cycles_per_bit clock_error delay noise frames seed
//   clock_error  in 0.1 %: node 1 runs that much slow, node 2 that much fast
//   delay        TXD to bus delay in clocks
//   noise        0 none, 1 long disturbances, 2 glitches of 1 to 3 clocks
// Fails on a corrupted frame, or a frame reported sent that an error-active node
// never got. Without noise it also fails on any error flag or duplicate.
#include "Vcan_unit.h"
#include "Vcan_unit___024root.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <map>
#include <array>
#include <random>
#include <vector>
#include <algorithm>
typedef std::array<uint8_t,13> Frame;
struct Node {
  Vcan_unit *m; long period, next; int s1=1,s2=1;
  std::deque<std::pair<long,int>> line; int out=1;   // delayed TXD
  std::deque<uint8_t> tx; std::vector<uint8_t> rx;
  bool busy=false; Frame cur; int sent=0; bool waspassive=false; int stuck_rx=-1;
};
static std::mt19937 rng;
static int R(int n){ return rng()%n; }
int main(int argc,char**argv){
  int len   = atoi(argv[1]);
  int ppm   = atoi(argv[2]);      // clock error of nodes 1 and 2 (+/-), in 1/1000
  int delay = atoi(argv[3]);      // TXD to bus delay in clocks
  int noise = atoi(argv[4]);      // 0 none, 1 bus noise
  int frames= atoi(argv[5]);
  rng.seed(atoi(argv[6]));
  Node n[3];
  for(int i=0;i<3;i++){ n[i].m=new Vcan_unit; n[i].period=1000+(i==1?ppm:i==2?-ppm:0); n[i].next=R(1000);
    auto*m=n[i].m; m->clk=0; m->reset_n=0; m->on=0; m->len=len; m->rxd=1; m->tx_empty=1; m->tx_head=0; m->rx_room=1; m->eval();
    m->reset_n=1; m->eval(); }
  std::map<Frame,std::array<int,3>> got;    // deliveries per node
  std::map<Frame,int> owner; std::vector<Frame> done; std::map<Frame,std::array<bool,3>> excused;
  long T=0, bit=1000L*len, noise_until=0, noise_at=20*bit; int nval=0;
  int queued=0, completed=0, corrupt=0, errors_seen=0, busoffs=0;
  long lastprogress=0, holdoff=20*bit, ncyc=0;
  while(true){
    // next clock edge of any node
    int k=0; for(int i=1;i<3;i++) if(n[i].next<n[k].next) k=i;
    T=n[k].next; n[k].next+=n[k].period; Node&a=n[k]; auto*m=a.m; ncyc++;
    int bus=1;
    for(int i=0;i<3;i++){ while(!n[i].line.empty() && n[i].line.front().first<=T){ n[i].out=n[i].line.front().second; n[i].line.pop_front(); } bus&=n[i].out; }
    if(noise && queued<frames){
      if(T>=noise_at){ noise_until=T+1000L*(1+R(noise==2?3:len*3)); nval=R(4)?0:1; noise_at=T+bit*(20+R(600)); }
      if(T<noise_until) bus=nval;
    }
    // new frames
    if(T>holdoff && queued<frames){
      int burst = R(3)==0 ? 3 : R(2)==0 ? 2 : 1;
      int start=R(3);
      for(int b=0;b<burst;b++){ Node&s=n[(start+b)%3]; if(s.busy) continue;
        Frame f{}; int ext=R(2), rtr=R(10)==0, dlc=R(16)<14?R(9):9+R(7);
        unsigned id=rng()&(ext?0x1FFFFFFF:0x7FF); if(R(4)==0) id=0; if(R(6)==0) id=ext?0x1FFFFFFF:0x7FF;
        id=(id&~3u)|((start+b)%3);                     // never two senders with one identifier
        f[0]=ext<<7|rtr<<6|dlc; f[1]=id>>24; f[2]=id>>16; f[3]=id>>8; f[4]=id;
        int nb=rtr?0:std::min(dlc,8); int style=R(4);
        for(int j=0;j<nb;j++) f[5+j]= style==0?0: style==1?0xFF: rng()&0xFF;
        if(owner.count(f)) continue;
        owner[f]=(start+b)%3; got[f]={0,0,0}; excused[f]={false,false,false};
        s.cur=f; s.busy=true; s.sent=0; for(int j=0;j<13;j++) s.tx.push_back(f[j]); queued++;
      }
      holdoff=T+bit*(R(3)==0?R(3):R(200));
    }
    a.s2=a.s1; a.s1=bus;
    m->rxd=a.s2; m->on=1; m->tx_empty=a.tx.empty(); m->tx_head=a.tx.empty()?0:a.tx.front(); m->rx_room=1;
    m->clk=0; m->eval();
    int take=m->tx_take, put=m->rx_put; uint8_t rb=m->rx_byte;
    m->clk=1; m->eval();
    if(take) a.tx.pop_front();
    if(put){ a.rx.push_back(rb); if(a.rx.size()==13){ Frame f; std::copy(a.rx.begin(),a.rx.end(),f.begin()); a.rx.clear();
        auto it=owner.find(f); if(it==owner.end()||it->second==k){ corrupt++; printf("CORRUPT/self delivery at node %d\n",k);} else got[f][k]++; lastprogress=T; } }
    int txd=m->txd; int prev=a.line.empty()?a.out:a.line.back().second;
    if(txd!=prev) a.line.push_back({T+1000L*delay,txd});
    if(m->rootp->can_unit__DOT__state==17) errors_seen++;
    if(m->passive||m->bus_off) for(auto&s:n) if(s.busy) excused[s.cur][k]=true;
    if(a.busy){
      if(a.tx.empty() && m->pending) a.sent=1;
      if(a.sent && !m->pending){ a.busy=false; done.push_back(a.cur); completed++; lastprogress=T; }
    }
    if(queued>=frames && !n[0].busy && !n[1].busy && !n[2].busy && T>lastprogress+40*bit) break;
    if(T>lastprogress+bit*60000 && (n[0].busy||n[1].busy||n[2].busy)){
      printf("STUCK: queued %d done %d;",queued,completed);
      for(int i=0;i<3;i++) printf(" n%d state=%d tec=%d rec=%d busy=%d off=%d", i,(int)n[i].m->rootp->can_unit__DOT__state,(int)n[i].m->rootp->can_unit__DOT__tec,(int)n[i].m->rootp->can_unit__DOT__rec,(int)n[i].busy,(int)n[i].m->bus_off);
      printf("\n"); return 2; }
  }
  int lost=0, lost_passive=0, dup=0;
  for(auto&f:done){ int o=owner[f]; for(int i=0;i<3;i++) if(i!=o){ if(got[f][i]==0){ if(excused[f][i]) lost_passive++; else lost++; } if(got[f][i]>1) dup++; } }
  bool bad = corrupt || lost || (!noise && (dup||errors_seen||lost_passive));
  printf("len=%d clk=+/-%.1f%% delay=%d noise=%d: sent %d lost %d lost-while-passive %d dup %d corrupt %d errflag-clocks %d -> %s\n",
    len,ppm/10.0,delay,noise,completed,lost,lost_passive,dup,corrupt,errors_seen,bad?"FAIL":"ok");
  return bad;
}
