import argparse
import json
import math
from pathlib import Path
from statistics import mean
from sklearn.metrics import cohen_kappa_score, mean_absolute_error
from evaluation.judge_schemas import WEIGHTS
ROOT=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(); p.add_argument('--split',choices=['development','heldout'],default='development'); args=p.parse_args()
    labels=json.loads((ROOT/'test_dataset/human_labels.json').read_text(encoding='utf-8'))
    if len({r['case_id'] for r in labels})!=len(labels): raise ValueError('Duplicate human labels')
    results=json.loads((ROOT/f'results/judge_results_{args.split}.json').read_text(encoding='utf-8'))
    by_id={r['case_id']:r for r in results if r['status']=='success'}
    pairs=[(h,by_id[h['case_id']]) for h in labels if h['case_id'] in by_id]
    if len(pairs)<20: raise ValueError(f'Need 20 matched human labels; found {len(pairs)}')
    report={'matched_cases':len(pairs),'criteria':{}}
    for k in WEIGHTS:
        a,b=zip(*[(h[k],j[k]) for h,j in pairs])
        if any(type(x)!=int or not 1<=x<=5 for x in a): raise ValueError('Human scores must be integers 1–5')
        kap=float(cohen_kappa_score(a,b,labels=[1,2,3,4,5],weights='quadratic'))
        report['criteria'][k]=dict(mae=float(mean_absolute_error(a,b)),weighted_kappa=kap if math.isfinite(kap) else None,exact_agreement=mean(x==y for x,y in zip(a,b)),within_one_point_agreement=mean(abs(x-y)<=1 for x,y in zip(a,b)))
    text=json.dumps(report,indent=2); print(text)
    (ROOT/f'results/judge_agreement_{args.split}.json').write_text(text,encoding='utf-8')

if __name__=='__main__': main()
