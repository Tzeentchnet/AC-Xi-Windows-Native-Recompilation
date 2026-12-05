/* ACXi port tools, 2026-12-05. SPDX-License-Identifier: MPL-2.0
 *
 * Driver for blocktest.py: runs one page compiled twice, once with
 * per-instruction budget charging (page_exact) and once with per-block
 * charging (page_block), from every label and from random states, and
 * compares the results. Guest memory is a 4 GiB reservation per variant;
 * pages are committed on first touch and filled from the trial seed, so both
 * variants see the same contents.
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include "acxi_aot.h"

int32_t page_exact(AcxiContext*,uint8_t*,uint32_t,uint64_t*);
int32_t page_block(AcxiContext*,uint8_t*,uint32_t,uint64_t*);
extern const uint32_t acxi_labels[],acxi_lengths[];
extern const unsigned acxi_label_count;

#define SPACE 0x100000000ull
#define PAGE 4096u
#define MAX_TOUCHED 8192
#define NULL_SIZE 0x1000u
#define BUDGET 4096u

typedef struct {uint8_t*base;uint32_t touched[MAX_TOUCHED];unsigned count;int overflow;} Region;
static Region regions[2];
static uint64_t trial_seed;

static uint64_t mix(uint64_t x){x+=0x9e3779b97f4a7c15ull;x=(x^(x>>30))*0xbf58476d1ce4e5b9ull;x=(x^(x>>27))*0x94d049bb133111ebull;return x^(x>>31);}

static LONG CALLBACK on_fault(EXCEPTION_POINTERS*info){
    if(info->ExceptionRecord->ExceptionCode!=EXCEPTION_ACCESS_VIOLATION)return EXCEPTION_CONTINUE_SEARCH;
    uint8_t*address=(uint8_t*)info->ExceptionRecord->ExceptionInformation[1];
    for(int i=0;i<2;++i){
        Region*r=&regions[i];
        if(address<r->base||address>=r->base+SPACE)continue;
        uint32_t page=(uint32_t)((uint64_t)(address-r->base)/PAGE);
        uint8_t*p=r->base+(uint64_t)page*PAGE;
        if(!VirtualAlloc(p,PAGE,MEM_COMMIT,PAGE_READWRITE))return EXCEPTION_CONTINUE_SEARCH;
        uint64_t*words=(uint64_t*)p;
        for(unsigned w=0;w<PAGE/8;++w)words[w]=mix(trial_seed^((uint64_t)page<<12)^w);
        if(r->count<MAX_TOUCHED)r->touched[r->count++]=page;else r->overflow=1;
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

static int cmp_u32(const void*a,const void*b){uint32_t x=*(const uint32_t*)a,y=*(const uint32_t*)b;return x<y?-1:x>y;}

static void reset(void){
    for(int i=0;i<2;++i){
        Region*r=&regions[i];
        for(unsigned j=0;j<r->count;++j)VirtualFree(r->base+(uint64_t)r->touched[j]*PAGE,PAGE,MEM_DECOMMIT);
        r->count=0;r->overflow=0;
    }
}

/* Same pages touched with the same contents. Returns 0 if equal. */
static int memory_differs(void){
    Region*a=&regions[0],*b=&regions[1];
    if(a->overflow||b->overflow)return -1;
    if(a->count!=b->count)return 1;
    qsort(a->touched,a->count,4,cmp_u32);qsort(b->touched,b->count,4,cmp_u32);
    for(unsigned i=0;i<a->count;++i){
        if(a->touched[i]!=b->touched[i])return 1;
        if(memcmp(a->base+(uint64_t)a->touched[i]*PAGE,b->base+(uint64_t)b->touched[i]*PAGE,PAGE))return 1;
    }
    return 0;
}

static void random_state(AcxiContext*c,uint32_t label,uint64_t seed){
    uint64_t s=seed;
    for(int i=0;i<15;++i){s=mix(s);c->regs[i]=(uint32_t)s;}
    /* A few small values and plausible stack pointers keep paths varied. */
    s=mix(s);if(s&1)c->regs[(s>>1)%13]=(uint32_t)(s>>8)&0xff;
    s=mix(s);c->regs[13]=0x10000000u+((uint32_t)s&0x0ffffff0u);
    for(int i=0;i<64;++i){s=mix(s);c->extregs[i]=(uint32_t)s;}
    s=mix(s);c->cpsr=((uint32_t)s&0xf8000000u)|0x10u|((label&1u)<<5);
    s=mix(s);c->fpscr=(uint32_t)s&0x03c00000u;
    c->regs[15]=label&~1u;
}

typedef struct {AcxiContext c;int32_t result;uint64_t remaining;} Outcome;

static Outcome run(int variant,const AcxiContext*start,uint64_t budget){
    Outcome o;o.c=*start;o.remaining=budget;
    acxi_aot_exclusive_valid=false;
    o.result=(variant?page_block:page_exact)(&o.c,regions[variant].base,NULL_SIZE,&o.remaining);
    return o;
}

static unsigned failures,printed;
static void report(const char*what,uint32_t label,uint64_t seed,const Outcome*a,const Outcome*b){
    ++failures;
    if(printed++>=20)return;
    printf("FAIL %s label 0x%x seed 0x%llx: exact result %d remaining %llu pc 0x%x; block result %d remaining %llu pc 0x%x\n",
           what,label,(unsigned long long)seed,a->result,(unsigned long long)a->remaining,a->c.regs[15],
           b->result,(unsigned long long)b->remaining,b->c.regs[15]);
}

int main(int argc,char**argv){
    unsigned trials=argc>1?(unsigned)atoi(argv[1]):2;
    uint64_t base_seed=argc>2?strtoull(argv[2],NULL,0):1;
    for(int i=0;i<2;++i){
        regions[i].base=VirtualAlloc(NULL,SPACE,MEM_RESERVE,PAGE_NOACCESS);
        if(!regions[i].base){fprintf(stderr,"cannot reserve guest space\n");return 2;}
    }
    AddVectoredExceptionHandler(1,on_fault);
    unsigned runs=0,compared_ticks=0,skipped=0,steps=0;
    for(unsigned l=0;l<acxi_label_count;++l){
        uint32_t label=acxi_labels[l];
        for(unsigned t=0;t<trials;++t){
            uint64_t seed=mix(base_seed^((uint64_t)label<<20)^t);
            AcxiContext start;random_state(&start,label,seed);
            /* Full run: same final state and result; the same ticks unless
             * the run stopped inside a block (memory error) or ran out. */
            trial_seed=seed;
            Outcome a=run(0,&start,BUDGET),b=run(1,&start,BUDGET);
            int memory=memory_differs();reset();++runs;
            if(memory<0||a.result==-1){++skipped;}
            else{
                if(a.result!=b.result||memcmp(&a.c,&b.c,sizeof a.c)||memory)report("run",label,seed,&a,&b);
                else if(a.result!=-2){++compared_ticks;if(a.remaining!=b.remaining)report("ticks",label,seed,&a,&b);}
            }
            /* Step: budget 1 in the block build runs the rest of the block,
             * which must equal the exact build given that block's length. */
            trial_seed=seed^0x5555;
            a=run(0,&start,acxi_lengths[l]);b=run(1,&start,1);
            memory=memory_differs();reset();++steps;
            if(memory<0)++skipped;
            else if(a.result!=b.result||memcmp(&a.c,&b.c,sizeof a.c)||memory||(a.result!=-2&&a.remaining!=b.remaining))
                report("step",label,seed,&a,&b);
        }
    }
    printf("labels %u runs %u steps %u ticks_compared %u skipped %u failures %u\n",
           acxi_label_count,runs,steps,compared_ticks,skipped,failures);
    return failures?1:0;
}
