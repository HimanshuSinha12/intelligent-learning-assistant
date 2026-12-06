"""Online quality evaluation; independent of the offline benchmark."""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='online-judge')
_slots = BoundedSemaphore(32)


def _evaluate(settings, task, task_id, output_id, model, request, evidence, output):
    try:
        import mlflow
        from mlflow.tracking import MlflowClient
        from evaluation.llm_judge import LLMJudge
        from evaluation.judge_schemas import WEIGHTS
        client = MlflowClient(tracking_uri=os.getenv('MLFLOW_TRACKING_URI', 'http://127.0.0.1:5000'))
        name = 'EduSync-Online-Judge'
        experiment = client.get_experiment_by_name(name)
        if experiment is None:
            try:
                eid = client.create_experiment(name)
            except Exception:
                experiment = client.get_experiment_by_name(name)
                if experiment is None:
                    raise
                eid = experiment.experiment_id
        else:
            eid = experiment.experiment_id
        run = client.create_run(eid, tags={'mlflow.runName': task, 'task_id': str(task_id), 'output_id': str(output_id)})
        rid = run.info.run_id
        status = 'FAILED'
        try:
            judge = LLMJudge(settings)
            family = os.getenv('JUDGE_FAMILY', '').strip().lower()
            if not family:
                raise ValueError('Set JUDGE_FAMILY')
            # Model IDs normally contain the family; explicit check also covers identical IDs.
            if model.lower() == judge.model.lower() or family in model.lower().split('/')[-1]:
                raise ValueError('Judge and candidate must use different model families')
            for k, v in {'task': task, 'candidate_model': model, 'judge_model': judge.model, 'judge_family': family}.items():
                client.log_param(rid, k, v)
            result = judge.evaluate(task, request, evidence, output,
                'No human reference available. Assess against the supplied request and evidence only; do not invent expected facts.')
            for key in (*WEIGHTS, 'overall_score', 'overall_percentage', 'prompt_tokens', 'completion_tokens', 'estimated_cost_usd', 'latency_seconds'):
                client.log_metric(rid, key, float(result[key]))
            client.log_metric(rid, 'hallucination_count', len(result['hallucinations']))
            client.log_metric(rid, 'missing_information_count', len(result['missing_information']))
            client.log_dict(rid, result, 'judge_result.json')
            status = 'FINISHED'
        finally:
            client.set_terminated(rid, status=status)
    except Exception:
        logger.exception('Online judge failed for task %s', task_id)
    finally:
        _slots.release()


def submit_online_judge(*, settings, task, task_id, output_id, model, request, chunks, output):
    """Submit snapshots only; never pass a Streamlit context or database connection."""
    if os.getenv('ENABLE_ONLINE_JUDGE', 'false').lower() not in ('true', '1', 'yes'):
        return
    if not _slots.acquire(blocking=False):
        logger.warning('Online judge queue full; skipped task %s', task_id)
        return
    try:
        evidence = [c.model_dump(mode='json') for c in chunks]
        _executor.submit(_evaluate, settings, task, task_id, output_id, str(model), request, evidence, output.model_dump(mode='json'))
    except Exception:
        _slots.release()
        logger.exception('Could not submit online judge task %s', task_id)
