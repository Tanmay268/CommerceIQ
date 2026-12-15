"""Answer scoring. Deliberately strict on numbers (exact for counts, <=0.2% or one-decimal rounding for the rest) and
independent of how the model phrases things (K/M/L/Cr suffixes, commas, currency symbols are parsed)."""

import re

_NUM = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)\s*(crore|cr|lakh|lac|million|mn|m|thousand|k|l|%|billion|bn|b)?\b", re.I)
_MULT = {"crore": 1e7, "cr": 1e7, "lakh": 1e5, "lac": 1e5, "l": 1e5, "million": 1e6, "mn": 1e6, "m": 1e6,
         "thousand": 1e3, "k": 1e3, "billion": 1e9, "bn": 1e9, "b": 1e9}
_NEG_WORDS = re.compile(r"decreas|declin|drop|fell|fall|down|lower|reduc|dipp|negative|shrank|−|-\s?\d", re.I)


def parse_numbers(text: str) -> list:
    """-> list of (value, had_suffix)."""
    out = []
    for m in _NUM.finditer(text.replace("\u20b9", " ")):
        raw, suf = m.group(1), (m.group(2) or "").lower()
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        mult = _MULT.get(suf)
        out.append((v * mult if mult else v, bool(mult)))
    return out


def num_match(expected: float, x: float, had_suffix: bool = False) -> bool:
    if float(expected).is_integer() and not had_suffix:
        return abs(x - expected) < 0.5
    d = abs(x - expected)
    return d <= 0.002 * abs(expected) or (abs(expected) < 1000 and d <= 0.051)


def _has_number(text: str, expected: float) -> bool:
    nums = parse_numbers(text)
    if expected < 0:
        return any(num_match(abs(expected), abs(x), s) for x, s in nums) and bool(_NEG_WORDS.search(text))
    return any(num_match(expected, abs(x), s) for x, s in nums)


def score_text(expect: dict, text: str) -> dict:
    low = text.lower()
    nums_ok = [_has_number(text, v) for v in expect["numbers"]]
    ents_ok = [e.lower() in low for e in expect["entities"]]
    any_ok = [any(s.lower() in low for s in g) for g in expect["any_of"]]
    return {"numbers": nums_ok, "entities": ents_ok, "any_of": any_ok, "correct": bool(text.strip()) and all(nums_ok + ents_ok + any_ok)}


def result_cells(results) -> tuple:
    nums, strs = [], []
    for out in results:
        for row in out.result.rows:
            for v in row:
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    nums.append(float(v))
                elif v is not None:
                    strs.append(str(v).lower())
    return nums, strs


def score_execution(expect: dict, results) -> bool:
    """Did the tool results themselves contain the expected values (independent of the wording of the answer)?"""
    if not results:
        return False
    nums, strs = result_cells(results)
    ok_n = all(any(abs(abs(x) - abs(v)) <= max(1e-4 * abs(v), 0.011) for x in nums) for v in expect["numbers"])
    ok_e = all(any(e.lower() in s for s in strs) for e in expect["entities"])
    return ok_n and ok_e


def ungrounded_numbers(answer: str, question: str, results) -> list:
    """Numbers in the answer that appear in no tool result (hallucination proxy). Ignores years, days and
    figures already stated in the question."""
    nums, _ = result_cells(results)
    q_nums = {x for x, _ in parse_numbers(question)}
    bad = []
    for x, suffix in parse_numbers(answer):
        x = abs(x)
        if x <= 31 or 1990 <= x <= 2100 or x in q_nums:
            continue
        if not any(abs(x - abs(v)) <= max(0.002 * abs(v), 0.051) or abs(x - round(abs(v))) < 0.5 for v in nums):
            # allow simple derived rounding such as 54.0M of 54,036,430
            bad.append(x)
    return bad
