import os
import json
from dataclasses import replace
from time import perf_counter
import mlflow
from config import get_settings, PROMPTS_DIR
from llm.provider import OpenAIProvider
from evaluation.judge_schemas import JudgeScore

RUBRICS = {
    'notes_generation': 'Concept coverage, readability, citation accuracy and organization.',
    'question_generation': 'Correct answers, plausible distractors, difficulty, diversity and ambiguity.',
    'answer_evaluation': 'Grading accuracy, partial marks, fairness and feedback correctness.',
    'learning_plan': 'Personalization, weak-topic prioritization, feasibility and actionability.'
}

class LLMJudge:
    def __init__(self, settings=None):
        settings = settings or get_settings()
        self.model = os.environ['JUDGE_MODEL']
        self.max_tokens = int(os.getenv('JUDGE_MAX_TOKENS', '2000'))

        api_key = settings.llm_api_key or settings.openai_api_key
        base_url = settings.llm_base_url or settings.openai_base_url
        
        if not api_key:
             raise ValueError("Configure LLM_API_KEY or OPENAI_API_KEY")

        settings = replace(
            settings,
            openai_api_key=api_key,
            openai_base_url=base_url,
        )
        settings = replace(settings, temperature=float(os.getenv('JUDGE_TEMPERATURE', '0')), input_cost_per_1m=float(os.environ['JUDGE_INPUT_COST_PER_1M']), output_cost_per_1m=float(os.environ['JUDGE_OUTPUT_COST_PER_1M']))
        self.provider = OpenAIProvider(settings, self.model)
        self.prompt = (PROMPTS_DIR / 'judge_prompt.md').read_text(encoding='utf-8')

    @mlflow.trace(name='llm_judge_evaluation', span_type='CHAIN')
    def evaluate(self, task, user_request, source_material, generated_output, expected_outcome):
        payload = dict(task=task, user_request=user_request, source_material=source_material, generated_output=generated_output, expected_outcome=expected_outcome, task_rubric=RUBRICS[task])
        start = perf_counter()
        response = self.provider.complete_json(self.prompt, json.dumps(payload, ensure_ascii=False), self.max_tokens)
        score = JudgeScore.model_validate_json(response.text)
        return dict(**score.model_dump(), overall_score=score.overall_score, overall_percentage=score.overall_score*20, judge_model=response.model, prompt_tokens=response.prompt_tokens, completion_tokens=response.completion_tokens, estimated_cost_usd=response.cost_usd, latency_seconds=perf_counter()-start)
