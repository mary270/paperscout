"""The judge's verdict, and the give_verdict tool the model must call to give it.

The model never writes a verdict as free text. It is forced to call give_verdict, and the
arguments are checked against `Verdict`. A verdict that fails the check goes back to the
model with the reason, once (see judge.py).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

KEEP_THRESHOLD = 0.5
# The unclear band (Laraib's note 2): a first verdict scored from UNCLEAR_LOW up to, but not
# including, UNCLEAR_HIGH must look at past corrections and saved papers before it counts.
UNCLEAR_LOW = 0.40
UNCLEAR_HIGH = 0.70


class Verdict(BaseModel):
    model_config = ConfigDict(extra='forbid')

    decision: Literal['keep', 'skip'] = Field(
        description='keep if the paper is relevant to the research topic, otherwise skip.'
    )
    score: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            'How relevant the paper is to the research topic, from 0 (unrelated) to 1 '
            f'(squarely on topic). {KEEP_THRESHOLD} or more means keep.'
        ),
    )
    reason: str = Field(
        min_length=20,
        max_length=600,
        description=(
            'One to three sentences on why, naming what in the title or abstract decided '
            'it (the task, the data, the method). Do not repeat the title.'
        ),
    )

    @model_validator(mode='after')
    def decision_matches_score(self):
        # A "keep" with a score of 0.2 is a contradiction, not a judgement call. Catching it
        # here sends it back to the model instead of saving a verdict that disagrees with
        # itself.
        expected = 'keep' if self.score >= KEEP_THRESHOLD else 'skip'
        if self.decision != expected:
            raise ValueError(
                f'decision is "{self.decision}" but score {self.score} means "{expected}" '
                f'(keep when the score is {KEEP_THRESHOLD} or more). Make them agree.'
            )
        return self


def verdict_tool():
    """The give_verdict tool definition, built from `Verdict` so the two cannot drift."""
    schema = Verdict.model_json_schema()
    schema.pop('title', None)
    for field in schema['properties'].values():
        field.pop('title', None)
    return {
        'name': 'give_verdict',
        'description': (
            'Give your verdict on the paper. Call this exactly once, after reading the paper '
            'and the research topic.'
        ),
        'parameters': schema,
    }


def explain_errors(error):
    """A pydantic ValidationError as short lines the model can act on."""
    lines = []
    for item in error.errors():
        where = '.'.join(str(part) for part in item['loc']) or 'verdict'
        message = item['msg'].removeprefix('Value error, ')
        lines.append(f'- {where}: {message}')
    return '\n'.join(lines)
