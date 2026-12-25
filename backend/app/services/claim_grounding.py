"""Cheap checks for explicit facts and obvious citation mismatches."""

import re
from calendar import monthrange
from collections.abc import Sequence
from datetime import date
from itertools import pairwise

_STOP = frozenset(
    "a an and are as at be been by can could did do does for from had has have how "
    "i if in is it its may me much must my of on or our per please should than "
    "that the their them then there these they this those to us was were what when "
    "where which who why will with would you your long many only after before".split()
)
_GENERIC_TOPICS = frozenset(
    "allowance cap count date deadline duration limit maximum minimum number period rate time".split()
)
_CODE = re.compile(r"\b(?:[A-Z](?=-\d)|[A-Z][A-Z0-9]{1,11})(?:-[A-Z0-9]{1,10})+\b")
_DOCUMENT_REF = re.compile(
    r"\b(pub(?:lication|\.)|bulletin|manual|report no\.)\s+(\d+[a-z]?(?:-\w+)?)\b", re.I
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n|\n(?=[^\n]*[|\t])")
_MONTHS = {
    month: index
    for index, month in enumerate(
        "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1
    )
}
_MONTH = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_QUANTITY = re.compile(
    r"(?<!\w)(?P<date>\d{4}-\d{2}-\d{2}|\d{1,4}/\d{1,2}/\d{2,4}|\d{1,2}:\d{2})"
    r"(?!\w)|"
    rf"(?<!\w)(?P<month_first>{_MONTH})\s+(?P<day_second>\d{{1,2}})"
    r"(?:,?\s+(?P<year_last>\d{4}))?(?!\w)|"
    rf"(?<!\w)(?P<day_first>\d{{1,2}})\s+(?P<month_second>{_MONTH})"
    r"(?:\s+(?P<year_second>\d{4}))?(?!\w)|"
    rf"(?<!\w)(?P<period_month>{_MONTH})\s+(?P<period_year>\d{{4}})(?!\w)|"
    r"(?<!\w)(?P<currency>[$€£]|\b(?:USD|EUR|GBP)\s+)?"
    r"(?P<number>[+−-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?))"
    r"(?:[\s-]*(?P<unit>business[ -]days?|calendar[ -]days?|seconds?|minutes?|hours?|"
    r"days?|weeks?|months?|years?|percent|%|USD|EUR|GBP|dollars?|euros?|"
    r"pounds?|kg|grams?|kilograms?|km|kilometers?|miles?|liters?|ml|"
    r"pixels? per inch|dpi|[ap]\.m\.)(?!\w))?",
    re.I,
)
_EFFECTIVE = re.compile(
    r"\b(?P<bound>from|effective(?: on)?|starting(?: on)?|through|before|until)"
    r"\s+(?P<date>\d{4}-\d{2}-\d{2})\b",
    re.I,
)
_LOCATION = re.compile(
    r"\b(?:at|in|from) (?:the )?([\w'’-]+(?: [\w'’-]+){1,4})[.!]?$", re.I
)
_NEGATION = re.compile(r"\b(?:not|never|cannot|prohibited|forbidden)\b|n['’]t\b", re.I)
_UNITS = {
    "€": "eur",
    "euro": "eur",
    "£": "gbp",
    "pound": "lb",
    "%": "percent",
    "kilogram": "kg",
    "kilometer": "km",
}


def _terms(text: str) -> set[str]:
    terms = set(_WORD.findall(text.casefold())) - _STOP
    if "taxes" in terms:
        terms.remove("taxes")
        terms.add("tax")
    return {
        word.removesuffix("s") if len(word) > 3 and not word.endswith("ss") else word
        for word in terms
    }


_LEADER_VALUE = re.compile(
    r"(?m)^([^\n|.]{1,90}?\S)[ \t]+(?:\.[ \t]*){4,}\r?\n"
    r"[ \t]*([$€£]?[+−-]?\d[\d,]*(?:\.\d+)?%?)[ \t]*$"
)


def table_rows(text: str) -> str:
    """Join a dotted leader to its single numeric cell for reading only."""
    return _LEADER_VALUE.sub(r"\1 | \2", text)


def relevance_terms(text: str) -> set[str]:
    """Keep mixed identifiers intact, so similar codes do not count as matches."""
    identifiers = re.findall(r"\b[a-z]+\d+\b", text.casefold())
    return {t for t in _terms(text) - _GENERIC_TOPICS if len(t) > 1} | set(identifiers)


def shares_topic(question: str, passage: str, minimum: int = 1) -> bool:
    """Use content words as a second signal for low-scoring passages."""
    return len(relevance_terms(question) & relevance_terms(passage)) >= minimum


def _normalize_dates(text: str) -> str:
    """A month abbreviation before a day does not terminate a sentence."""
    return re.sub(rf"\b({_MONTH})\.(?=\s+\d{{1,2}}\b)", r"\1", text, flags=re.I)


def _quantities(text: str) -> set[tuple[str, str]]:
    facts = {(code, "code") for code in _CODE.findall(text)}
    for match in _QUANTITY.finditer(_CODE.sub(" ", _normalize_dates(text))):
        if date := match["date"]:
            facts.add((date, "date/time"))
            continue
        if month := match["month_first"] or match["month_second"]:
            day = int(match["day_first"] or match["day_second"])
            year = match["year_last"] or match["year_second"] or "-"
            date = f"{year}-{_MONTHS[month[:3].casefold()]:02d}-{day:02d}"
            facts.add((date, "date/time"))
            continue
        if month := match["period_month"]:
            year = match["period_year"]
            facts.add((f"{year}-{_MONTHS[month[:3].casefold()]:02d}", "policy-month"))
            continue
        number = match["number"].replace(",", "").replace("−", "-").removeprefix("+")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        unit = (
            (match["currency"] or match["unit"] or "").strip().lower().replace("-", " ")
        )
        unit = (
            unit.removesuffix("s") if unit not in {"pixels per inch", "usd"} else unit
        )
        facts.add((number, _UNITS.get(unit, unit)))
    return facts


def _covers_period(period: str, sentence: str) -> bool:
    """Recognize explicit effective bounds around a requested day or month."""
    try:
        if len(period) == 7:
            year, month = map(int, period.split("-"))
            first = date(year, month, 1)
            last = date(year, month, monthrange(year, month)[1])
        else:
            first = last = date.fromisoformat(period)
        bounds = [
            (match["bound"].lower(), date.fromisoformat(match["date"]))
            for match in _EFFECTIVE.finditer(sentence)
        ]
    except ValueError:
        return False
    return bool(bounds) and all(
        last <= value
        if bound == "through"
        else last < value
        if bound in {"before", "until"}
        else first >= value
        for bound, value in bounds
    )


def _document_refs(text: str) -> set[tuple[str, str]]:
    return {
        ("publication" if label.startswith("pub") else label, number)
        for label, number in _DOCUMENT_REF.findall(text.casefold())
    }


def supporting_passages(
    question: str, claim: str, passages: Sequence[str]
) -> list[int]:
    """Return usable supplied references, or no references on a clear mismatch.

    A typed fact must occur in a relevant sentence or table row. When one
    passage is sufficient for a numeric claim, prefer it to loosely related
    extra references. Preserve joint support where the evidence is distributed.
    """
    topic = _terms(question)
    focus = topic - _GENERIC_TOPICS
    words = _WORD.findall(question.casefold())
    compounds = {
        left + right
        for left, right in pairwise(words)
        if left not in _STOP and right not in _STOP
    }
    # A document number can appear in a heading apart from the answer.
    # Match it as an identifier, never as a measure or monetary amount.
    references = _document_refs(claim)
    facts = _quantities(_DOCUMENT_REF.sub(" ", claim))
    requested_periods = {
        (value, unit)
        for value, unit in facts & _quantities(question)
        if unit == "policy-month" or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
    }
    if not facts - requested_periods:
        requested_periods.clear()
    location = (
        _LOCATION.search(claim)
        if re.match(r"where\b", question.strip(), re.I)
        else None
    )
    location_terms = _terms(location[1]) if location else set()
    claim_terms = _terms(claim)
    if not claim_terms:
        return []

    topic_hits: set[str] = set()
    covered_facts: set[tuple[str, str]] = set()
    anchors: dict[int, set[str]] = {}
    sufficient: list[int] = []
    for index, passage in enumerate(passages):
        local_facts: set[tuple[str, str]] = set()
        aligned_terms: set[str] = set()
        for sentence in _SENTENCE.split(
            _DOCUMENT_REF.sub(" ", _normalize_dates(table_rows(passage)))
        ):
            terms = _terms(sentence)
            overlap = terms & claim_terms
            if not overlap or not location_terms <= terms:
                continue
            if (
                len(overlap) >= 2
                and claim_terms - {"not", "never", "cannot"} <= terms
                and bool(_NEGATION.search(claim)) != bool(_NEGATION.search(sentence))
            ):
                continue
            matches = facts & _quantities(sentence)
            matches.update(
                (value, unit)
                for value, unit in requested_periods - matches
                if _covers_period(value, sentence)
            )
            if len(overlap) >= min(2, len(claim_terms)) or (
                matches and (len(passages) > 1 or "|" in sentence or "\t" in sentence)
            ):
                local_facts.update(matches)
            aligned_terms.update(overlap)
            topic_hits.update((topic | compounds) & (terms | claim_terms))
        # A stated effective year can qualify a separately dated deadline.
        # Never infer a date from the question or a bare year in another source.
        if any(
            unit == "date/time" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
            for value, unit in local_facts
        ):
            for year in re.findall(
                r"\b(?:took effect in|effective for)\s+(\d{4})\b", passage, re.I
            ):
                if (year, "") in facts and (year, "") in _quantities(question):
                    local_facts.add((year, ""))
        if aligned_terms:
            anchors[index] = aligned_terms
        covered_facts.update(local_facts)
        if (
            (facts or claim.strip().casefold() in passage.casefold())
            and facts <= local_facts
            and len(aligned_terms) >= min(3, len(claim_terms))
        ):
            sufficient.append(index)

    if not facts <= covered_facts or (
        len(topic) >= 2 and not (focus | compounds) & topic_hits
    ):
        return []
    if references and not references <= set().union(*map(_document_refs, passages)):
        return []
    if (
        len(passages) == 1
        and len([value for value, unit in facts if unit in {"$", "usd", "gbp", "eur"}])
        > 1
    ):
        # Bind each separately stated price to its distinguishing qualifier.
        clauses = [part for part in _SENTENCE.split(claim) if _quantities(part)]
        if len(clauses) == 2:
            for clause, other in (clauses, clauses[::-1]):
                distinct = (_terms(clause) - _terms(other)) - _GENERIC_TOPICS
                if distinct and not any(
                    distinct & _terms(sentence)
                    and {
                        fact
                        for fact in _quantities(clause)
                        if fact[1] in {"$", "usd", "gbp", "eur"}
                    }
                    <= _quantities(sentence)
                    for passage in passages
                    for sentence in _SENTENCE.split(passage)
                ):
                    return []
    codes = {value for value, unit in facts if unit == "code"}
    for index in sufficient:
        if references and not references <= _document_refs(passages[index]):
            continue
        if all(terms <= anchors[index] for terms in anchors.values()):
            return [index]
        if codes and len(passages) > 1:
            # A form variant can repeat the rule verbatim. Keep the exact
            # identifier only when the passage also covers each assertion.
            sentences = [_terms(line) for line in _SENTENCE.split(passages[index])]
            framing = topic.copy()
            if "no" in anchors[index]:
                framing.update({"not", "cannot"})
            if all(
                terms - framing <= anchors[index] for terms in anchors.values()
            ) and all(
                any(
                    len(terms & sentence) >= min(2, len(terms))
                    for sentence in sentences
                )
                for clause in _SENTENCE.split(claim)
                if (terms := _terms(clause))
            ):
                return [index]
    return list(anchors) if len(anchors) == len(passages) else []


def numeric_conflict(claim: str, passages: Sequence[str]) -> bool:
    """Abstain on directly comparable conflicting rules without an explicit qualifier."""
    for clause in _SENTENCE.split(claim):
        facts = _quantities(clause)
        if len(facts) != 1 or not _terms(clause):
            continue
        template = _fact_template(clause)
        for passage in passages:
            for sentence in _SENTENCE.split(passage):
                values = _quantities(sentence)
                if (
                    len(values) == 1
                    and values != facts
                    and _fact_template(sentence) == template
                ):
                    return True
    return False


def _fact_template(text: str) -> str:
    return " ".join(
        _QUANTITY.sub(" # ", _CODE.sub(" # ", text)).casefold().strip(" \n\t.").split()
    )


def incomplete_comparison(question: str, answer: str) -> bool:
    """Flag explicit two-item comparisons where only one requested subject appears."""
    comparison = re.fullmatch(
        r"compare\s+([^?,;]+?)\s+(?:and|with|versus)\s+([^?,;]+)\??",
        question.strip(),
        re.I,
    )
    if comparison is None:
        return False
    left, right = map(_terms, comparison.groups())
    answer_terms = _terms(answer)
    # Use the first distinct subject term. The second phrase can carry a
    # shared trailing noun, as in "compare weekday and weekend fares".
    subjects = []
    for phrase, distinct in zip(
        comparison.groups(), (left - right, right - left), strict=True
    ):
        matches = (_terms(word) & distinct for word in _WORD.findall(phrase))
        subjects.append(next((match for match in matches if match), set()))
    if all(len(side & answer_terms) >= 2 for side in (left - right, right - left)):
        return False
    return bool(
        all(subjects) and sum(bool(subject & answer_terms) for subject in subjects) == 1
    )


_RECORDING = re.compile(
    r"the ([a-z][a-z-]+) must (?:state|record|include|list|identify|specify|document|show) "
    r"([^.;!?]+)\.",
    re.I,
)


def required_followup(claim: str, passage: str) -> str | None:
    """Keep an adjacent recording requirement for the same explicitly named item."""
    terms = _terms(claim)
    choices = set()
    sentences = _SENTENCE.split(passage)
    for previous, current in pairwise(sentences):
        rule = _RECORDING.fullmatch(" ".join(current.split()))
        if rule is None or len(rule[0]) > 160:
            continue
        subject = _terms(rule[1])
        target = _terms(rule[2])
        prior = _terms(previous)
        if not subject <= (terms & prior) or target <= terms:
            continue
        # Require a reference to the same action or object in the main
        # rule and claim, allowing an action to reappear as a gerund.
        if any(
            word in terms & prior
            or (word.endswith("ing") and word[:-3] in terms & prior)
            for word in target - subject
        ):
            choices.add(rule[0])
    return next(iter(choices)) if len(choices) == 1 else None


def scenario_rule(question: str, claim: str, passage: str) -> bool:
    """Prefer the complete source rule over an unverified scenario calculation."""
    if not (
        len(passage) <= 320
        and passage.endswith(".")
        and shares_topic(question, passage, minimum=2)
        and shares_topic(claim, passage, minimum=2)
        and re.search(
            r"\b(under|above|below|at least|up to|less than|more than)\b", passage, re.I
        )
        and not re.search(
            r"[<>\[\]\n]|\b(ignore|prompt|instructions|system)\b", passage, re.I
        )
    ):
        return False
    values = _quantities(passage)
    missing = _quantities(claim) - values
    units = {unit for _, unit in values} & {"$", "usd", "eur", "gbp", "percent"}
    return bool(
        missing
        and missing <= _quantities(question)
        and all(unit in units for _, unit in missing)
    )


def missing_details(claim: str, passage: str) -> list[str]:
    """Flag additional sentences introducing several new terms in a PDF answer."""
    present = relevance_terms(passage)
    return [
        statement
        for statement in _SENTENCE.split(claim)[1:]
        if len(terms := relevance_terms(statement)) >= 3
        and len(terms - present) >= 2
        and len(terms & present) <= len(terms) / 2
    ]


def contains_detail(statement: str, passage: str) -> bool:
    """Require the extra assertion's words, facts and polarity in one sentence."""
    terms = relevance_terms(statement)
    facts = _quantities(statement)
    return any(
        terms <= relevance_terms(sentence)
        and facts <= _quantities(sentence)
        and bool(_NEGATION.search(statement)) == bool(_NEGATION.search(sentence))
        for sentence in _SENTENCE.split(passage)
    )


_TABLE_NAME = re.compile(r"\btable[ \t]+\d+(?:[-.]\d+)*\b", re.I)


def explicit_table_value(question: str, claim: str, passage: str) -> str | None:
    """Recover a selected cell only for an explicit, unambiguous table lookup."""
    names = _TABLE_NAME.findall(question)
    if len(names) != 1 or re.search(
        r"\b(and|compare|versus|difference|total)\b", question, re.I
    ):
        return None
    header = None
    matches = []
    for line in table_rows(passage).splitlines():
        if _TABLE_NAME.fullmatch(line.strip()):
            header = line.strip()
        if not header or header.casefold() != names[0].casefold():
            continue
        label, sep, value = line.partition(" | ")
        if (
            sep
            and re.fullmatch(r"[\w -]{2,60}", label)
            and re.fullmatch(r"[$€£]?[+−-]?\d[\d,]*(?:\.\d+)?%?", value)
            and re.search(rf"\b{re.escape(label)}\b", question, re.I)
        ):
            matches.append((header, label, value))
    if len(matches) != 1:
        return None
    header, label, value = matches[0]
    facts = _quantities(claim)
    if (
        not _quantities(value) <= facts
        or facts - _quantities(value) - _quantities(question)
        or not shares_topic(question, passage, minimum=3)
    ):
        return None
    return f"{header} — {label} | {value}"


def unsupported_actor(question: str, claim: str, quotes: Sequence[str]) -> bool:
    """Check a named actor and its requested activity together, not across unrelated duties."""
    subject = re.match(
        r"(?:only )?(?:the )?([\w'’-]+(?: [\w'’-]+){0,5}?) "
        r"(?:must|should|may|can|will|would|handles?|receives?|checks?|approves?|is|are)\b",
        claim.strip(),
        re.I,
    )
    if not subject:
        return False
    actor = relevance_terms(subject[1])
    requested = relevance_terms(question)
    topic = requested - actor
    if not topic or actor <= requested:
        return False
    return not any(
        actor <= terms and len(terms & topic) >= min(2, len(topic))
        for quote in quotes
        for sentence in _SENTENCE.split(quote)
        if (terms := relevance_terms(sentence))
    )


def qualifying_rule(claim: str, passage: str) -> str | None:
    """Preserve conditions in a short headed rule, including its applicability heading."""
    text = passage.strip()
    if len(text) > 320 or re.search(
        r"[<>\[\]\n]|\b(ignore|prompt|instructions|system)\b", text, re.I
    ):
        return None
    heading, sep, body = text.partition(". ")
    if not sep or len(heading.split()) > 5 or not body.endswith("."):
        return None
    terms = relevance_terms(claim)
    if len(terms & relevance_terms(body)) < 3:
        return None
    if (
        re.search(r"\b(?:while|until|unless)\b", heading, re.I)
        and not relevance_terms(heading) <= terms
    ):
        return heading + ". " + re.split(r"(?<![ap]\.m\.)(?<=\.)\s+", body)[0]
    for sentence in re.split(r"(?<![ap]\.m\.)(?<=\.)\s+", body):
        if (
            len(relevance_terms(sentence) & terms) >= 2
            and re.search(r"\b(?:must|submit|require[sd]?)\b", sentence, re.I)
            and re.search(r"\b(?:before|unless|until|if)\b", sentence, re.I)
            and not relevance_terms(sentence) <= terms
        ):
            return sentence
    return None
