from pydantic import BaseModel, Field

WEIGHTS = dict(correctness=.25, faithfulness=.25, completeness=.15, relevance=.10, instruction_adherence=.10, task_specific_quality=.15)

class JudgeScore(BaseModel):
    correctness: int = Field(ge=1, le=5)
    faithfulness: int = Field(ge=1, le=5)
    completeness: int = Field(ge=1, le=5)
    relevance: int = Field(ge=1, le=5)
    instruction_adherence: int = Field(ge=1, le=5)
    task_specific_quality: int = Field(ge=1, le=5)
    hallucinations: list[str]
    missing_information: list[str]
    reasoning: str

    @property
    def overall_score(self):
        return round(sum(getattr(self, k)*w for k,w in WEIGHTS.items()), 3)
