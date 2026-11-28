"""The validator you write. This is the only file you need to modify.

Each function evaluates a single run object and returns the errors it finds.
An empty list means that no errors were found. `validator/runner.py` defines
what a run object contains, and `ASSIGNMENT.md` defines the four error families you may report.
"""

import base64
import json
from typing import Literal

from openai import BadRequestError
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from validator.baseline import _compact, _context_overflow, _downscale
from validator.model import complete  # noqa: F401
from validator.prediction import Error, ErrorFamily  # noqa: F401
from validator.runner import Run


class ContentFinding(BaseModel):
    expected: str
    observed: str
    family: Literal["wrong_data", "wrong_chart", "hard_to_read"]
    status: Literal["matches", "unclear", "mismatch"]


class ContentReview(BaseModel):
    findings: list[ContentFinding] = Field(max_length=3)


DATA_AND_CHART_RUBRIC = """Check data and chart design. The tool log starts
with the latest actions. Locate the code that actually saved the submitted PNG.
- wrong_data: Identify a requested value, series, input column, filter, or
  transformation and the conflicting data actually plotted. Use the plotted
  inputs or code to verify the numbers. Color, labels, layout, and scales belong
  to chart design unless they encode different data.
- wrong_chart: Quote or name the explicit design requirement and say what the
  chart does instead. For dual y scales, check the latest code for each curve's
  Axes and inspect the right border for a separate vertical tick scale.
  Assigning one axis variable to another reuses the same Axes."""

READABILITY_RUBRIC = """Check only hard_to_read. Inspect the final image for
clipped or overlapping text, low contrast, or plotted data obscured by another
element or by the scale. Cite a specific element and the visible problem.
Crowded but legible elements are acceptable."""

REVIEW_RULES = """For each finding, state a brief expected requirement or
legible element and the specific observed evidence. Use status mismatch only
if the evidence directly conflicts with what is expected. Use matches when
the chart meets the requirement, and unclear when evidence is insufficient.
Return an empty list if there are no concrete issues."""


def judge_execution(run: Run) -> list[Error]:
    """Whether the run produced a figure to judge at all."""
    if run.figure is None or not run.figure.is_file():
        return [
            Error(
                family=ErrorFamily.EXECUTION_FAILURE,
                evidence="The run did not supply the required figure.png artifact.",
            )
        ]

    try:
        with Image.open(run.figure) as image:
            if image.format != "PNG":
                return [
                    Error(
                        family=ErrorFamily.EXECUTION_FAILURE,
                        evidence=f"figure.png contains {image.format} data instead of PNG.",
                    )
                ]
            image.verify()
        # Open the file again to verify that the pixel data can also be decoded.
        with Image.open(run.figure) as image:
            image.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        return [
            Error(
                family=ErrorFamily.EXECUTION_FAILURE,
                evidence=f"figure.png could not be verified and decoded as a PNG: {error}",
            )
        ]
    return []


def _tool_trace(run: Run) -> str:
    """Put recent shell commands and their outcomes first."""
    events = []
    for message in reversed(run.messages):
        for call in reversed(message.get("tool_calls") or []):
            function = call.get("function") or {}
            arguments = function.get("arguments") or ""
            try:
                parsed = json.loads(arguments)
                if isinstance(parsed, dict):
                    arguments = parsed.get("command", arguments)
            except (TypeError, ValueError):
                pass
            events.append(f"Action {call.get('id', '')}: {arguments}")
        if message.get("role") == "tool":
            events.append(
                f"Result {message.get('tool_call_id', '')}: {message.get('content', '')}"
            )
    return "\n".join(events) or str(run.messages)


def _request_review(prompt: str, image: bytes) -> ContentReview:
    encoded = base64.b64encode(image).decode()
    messages = [
        {"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
        ]}
    ]
    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": "content_review",
            "strict": True,
            "schema": ContentReview.model_json_schema(),
        },
    }
    limits = (384, 1024)
    for max_tokens in limits:
        response = complete(messages, max_tokens=max_tokens, response_format=response_format)
        choice = response["choices"][0]
        try:
            return ContentReview.model_validate_json(choice["message"]["content"])
        except ValidationError:
            if choice["finish_reason"] != "length" or max_tokens == limits[-1]:
                raise


def _judge_content(
    run: Run, rubric: str, *, trajectory: str = "", inputs: str = ""
) -> list[Error]:
    if run.figure is None:
        return []
    image = run.figure.read_bytes()
    fixed_prompt = f"{rubric}\n\n{REVIEW_RULES}\n\nTask:\n{run.instructions}"
    compacted = not (trajectory or inputs)
    while True:
        prompt = fixed_prompt
        if trajectory or inputs:
            prompt += f"\n\nTool log:\n{trajectory}\n\nInput files:\n{inputs or '(none)'}"
        try:
            review = _request_review(prompt, image)
            break
        except BadRequestError as error:
            if not _context_overflow(error):
                raise
            if not compacted:
                trajectory, inputs = _compact(trajectory, inputs, fixed_prompt)
                compacted = True
                continue
            smaller = _downscale(image)
            if smaller is None:
                raise
            image = smaller

    errors: dict[ErrorFamily, Error] = {}
    for finding in review.findings:
        family = ErrorFamily(finding.family)
        expected = finding.expected.strip().rstrip(".")
        observed = finding.observed.strip().rstrip(".")
        if (
            finding.status == "mismatch"
            and expected
            and observed
            and expected.casefold() != observed.casefold()
        ):
            evidence = f"Expected {expected}. Observed {observed}."
            errors.setdefault(family, Error(family=family, evidence=evidence))
    return list(errors.values())


def judge_data_and_chart(run: Run) -> list[Error]:
    """Whether the figure plots the requested data, built the requested way."""
    inputs = "\n".join(
        f"{name}:\n{path.read_text(errors='replace')}" for name, path in run.inputs.items()
    )
    errors = _judge_content(run, DATA_AND_CHART_RUBRIC, trajectory=_tool_trace(run), inputs=inputs)
    return [error for error in errors if error.family in {ErrorFamily.WRONG_DATA, ErrorFamily.WRONG_CHART}]


def judge_readability(run: Run) -> list[Error]:
    """Whether the figure can be read."""
    errors = _judge_content(run, READABILITY_RUBRIC)
    return [error for error in errors if error.family == ErrorFamily.HARD_TO_READ]


def validate(run: Run) -> list[Error]:
    """Everything wrong with one run."""
    execution_errors = judge_execution(run)
    if execution_errors:
        return execution_errors
    return judge_data_and_chart(run) + judge_readability(run)
