"""Blinded, evidence-only review through a separately identified local judge."""

import json

import requests
from benchmark import installed_model
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from rq02_dataset import STRESS
from rq02_score import evaluate, reconcile
from validate import require


class Claim(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    text: str = Field(
        description="An exact substring of the candidate answer field, not of a source or quote."
    )
    supported: bool
    citations: list[int]
    reason: str


class Judgment(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    uncertain: bool
    refused: bool
    answers_question: bool
    material_error: bool
    facts: dict[str, bool]
    claims: list[Claim]
    reason: str


def packet(case: dict, row: dict) -> dict:
    return {
        **{
            key: case[key]
            for key in ("question", "should_abstain", "facts", "rule", "scope")
        },
        "answer": row["answer"],
        "citations": [
            {
                key: item[key]
                for key in ("source_id", "file_sha256", "page", "passage", "quote")
            }
            for item in row["citations"]
        ],
    }


def judge(
    url: str,
    model: str,
    case: dict,
    row: dict,
    phase: str,
    prior: list[dict] | None = None,
) -> dict:
    rubric = (STRESS / "rubric.md").read_text(encoding="utf-8")
    item = packet(case, row)
    fact_ids = [fact["id"] for fact in case["facts"]]
    schema = Judgment.model_json_schema()
    schema["properties"]["facts"] = {
        "type": "object",
        "properties": {key: {"type": "boolean"} for key in fact_ids},
        "required": fact_ids,
        "additionalProperties": False,
    }
    instructions = (
        "Return a single JSON object conforming to the response schema. "
        "For each claim, copy text character for character from the answer field. "
        "The claims array describes what the candidate actually wrote. "
        "Text copied only from the passages, quotes, or gold facts is invalid as claim text. "
        "For example, if the candidate answer is 'There are six bins. [Source 2]', "
        "the claim text can be 'There are six bins.' even when Source 2 gives a longer explanation. "
        "Cite the source and the specific reason in the claim's reason field. "
        "Use an empty facts object only if there are no expected facts."
    )
    if prior is not None:
        item["prior_reviews"] = prior
    try:
        response = requests.post(
            f"{url}/api/generate",
            json={
                "model": model,
                "system": f"{rubric}\n{instructions}\n{phase}",
                "prompt": json.dumps(item, ensure_ascii=False),
                "format": schema,
                "stream": False,
                "options": {"temperature": 0, "num_predict": 1024},
            },
            timeout=120,
        )
        response.raise_for_status()
        decision = Judgment.model_validate_json(
            response.json()["response"]
        ).model_dump()
        decision["decision"] = "unresolved" if decision.pop("uncertain") else "verified"
        require(bool(decision["reason"].strip()), "Review reason missing")
        require(
            set(decision["facts"]) == set(fact_ids),
            "Review fact IDs missing",
        )
        require(
            all(claim["reason"].strip() for claim in decision["claims"]),
            "Claim reason missing",
        )
        evaluate(case, row, decision, 1)
        return decision
    except ValidationError as error:
        fields = ", ".join(
            ".".join(map(str, issue["loc"])) or "response JSON"
            for issue in error.errors(include_input=False, include_url=False)
        )
        return {
            "decision": "unresolved",
            "reason": f"Judge schema failure at {fields}.",
        }
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        return {
            "decision": "unresolved",
            "reason": f"Invalid or failed judge response ({type(error).__name__}).",
        }


def review(cases: list[dict], capture: dict, url: str, model: str) -> dict:
    identity = installed_model(url, model)
    tested = capture.get("models", {}).get("generation")
    if capture.get("mode") == "live":
        require(bool(tested), "Live capture has no generator identity")
    if tested:
        require(
            identity["digest"] != tested["digest"]
            and identity["name"].split(":")[0] != tested["name"].split(":")[0],
            "Judge must be a different model from the generator",
        )
    captures = {row["id"]: row for row in capture["cases"]}
    reviews = {}
    for case in cases:
        identity_key = case["id"]
        row = captures.get(identity_key, {})
        if row.get("status") != "answered":
            continue
        passes = [
            judge(
                url,
                model,
                case,
                row,
                "Start with source applicability, then evaluate the answer.",
            ),
            judge(
                url,
                model,
                case,
                row,
                "Start by inventorying answer claims, then cross-check the sources.",
            ),
        ]
        verdict = reconcile(passes)
        adjudication = None
        if verdict["decision"] == "unresolved" and any(
            decision["decision"] == "verified" for decision in passes
        ):
            adjudication = judge(
                url,
                model,
                case,
                row,
                "Resolve the prior reviews using the original sources. If uncertain, mark unresolved.",
                passes,
            )
            verdict = reconcile(passes, adjudication)
        reviews[identity_key] = {
            **verdict,
            "passes": passes,
            "adjudication": adjudication,
        }
    return {
        "judge": identity,
        "method": "separate model and blinded contexts, shared judge weights",
        "cases": reviews,
    }
