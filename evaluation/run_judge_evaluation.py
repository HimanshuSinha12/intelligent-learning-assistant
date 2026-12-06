import argparse
import json
import os
from pathlib import Path
from statistics import mean
import mlflow
from evaluation.llm_judge import LLMJudge
from evaluation.judge_schemas import WEIGHTS

ROOT = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', choices=['development','heldout'], default='development')
    parser.add_argument('--limit', type=int, default=0, help='Maximum cases; zero means all')
    args = parser.parse_args()
    cases = [c for c in json.loads((ROOT/'test_dataset/judge_cases.json').read_text(encoding='utf-8')) if c['split']==args.split]
    if args.limit > 0: cases = cases[:args.limit]
    if not cases: raise ValueError('No cases for selected split')
    if len({c['case_id'] for c in cases}) != len(cases): raise ValueError('Duplicate case IDs')
    judge = LLMJudge()
    family = os.environ['JUDGE_FAMILY'].lower()
    if any(c['candidate_family'].lower()==family for c in cases): raise ValueError('Judge must belong to a different model family')
    mlflow.set_tracking_uri(os.getenv('MLFLOW_TRACKING_URI','http://127.0.0.1:5000'))
    mlflow.set_experiment('EduSync-LLM-Judge')
    results = []
    for model in sorted({c['candidate_model'] for c in cases}):
        rows = []
        with mlflow.start_run(run_name=f'{model}-{args.split}'):
            mlflow.log_params(dict(candidate_model=model, judge_model=judge.model, split=args.split))
            for c in cases:
                if c['candidate_model'] != model: continue
                row = {k:c[k] for k in ('case_id','candidate_model','task','split')}
                try:
                    row.update(judge.evaluate(**{k:c[k] for k in ('task','user_request','source_material','generated_output','expected_outcome')}), status='success')
                except Exception as exc:
                    row.update(status='error', error_type=type(exc).__name__)
                rows.append(row)
                print(row['case_id'], row['status'])
            good = [r for r in rows if r['status']=='success']
            mlflow.log_metric('judge_success_rate',len(good)/len(rows))
            if good:
                mlflow.log_metrics({f'avg_{k}':mean(r[k] for r in good) for k in [*WEIGHTS,'overall_score','latency_seconds']})
                mlflow.log_metric('successful_judge_cost_usd',sum(r['estimated_cost_usd'] for r in good))
            mlflow.log_dict({'results':rows},'judge_results.json')
        results.extend(rows)
    out = ROOT/'results'; out.mkdir(exist_ok=True)
    (out/f'judge_results_{args.split}.json').write_text(json.dumps(results,indent=2),encoding='utf-8')

if __name__=='__main__': main()
