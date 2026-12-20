"""Bewertung der Antworten je Fragetyp. Liefert immer einen Bewertungsvorschlag (1–4)."""
from __future__ import annotations

import math
import re

from .coderunner import run_code

SI_PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3,
             "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}


def normalize(text: str) -> str:
    text = (text or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("−", "-"), ("–", "-"),
                 ("·", "*"), ("×", "*"), ("µ", "u"), ("μ", "u"), ("ω", "ohm"), ("Ω", "ohm")):
        text = text.replace(a, b)
    text = re.sub(r"[^\w\s+\-*/=<>.,()^%]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _contains(text: str, term: str) -> bool:
    """Lange Begriffe dürfen Teil eines Wortes sein (Zenerdurchbruch), kurze nur ganze Wörter."""
    if not term:
        return False
    if len(term) <= 3:
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text) is not None
    return term in text


def grade_text(q: dict, answer: str) -> dict:
    norm = normalize(answer)
    found, missing = [], []
    for kw in q.get("keywords", []):
        alternatives = [normalize(a) for a in kw.split("|") if a.strip()]
        label = kw.split("|")[0].strip()
        if any(_contains(norm, alt) for alt in alternatives):
            found.append(label)
        else:
            missing.append(label)
    total = len(found) + len(missing)
    result = {"found": found, "missing": missing, "model_answer": q["answer"], "auto": total > 0}
    if not answer.strip():
        result.update(correct=False, score=0.0, suggested=1, message="Keine Antwort eingegeben.")
    elif total == 0:
        result.update(correct=None, score=None, suggested=None,
                      message="Vergleiche deine Antwort mit der Musterlösung und bewerte dich selbst.")
    else:
        score = len(found) / total
        need = q.get("keywords_min") or total
        if len(found) >= need:
            suggested, correct = (4 if score == 1 and len(norm) > 0 else 3), True
        elif len(found) >= max(1, need // 2):
            suggested, correct = 2, None
        else:
            suggested, correct = 1, False
        result.update(correct=correct, score=score, suggested=suggested,
                      message=f"{len(found)} von {total} Schlüsselbegriffen gefunden.")
    return result


_NUMBER_RE = re.compile(
    r"^\s*([-+]?\s*(?:\d{1,3}(?: \d{3})+|\d+)?(?:[.,]\d+)?)\s*(?:(?:[eE]|\*?10\^)\s*([-+]?\d+))?\s*(.*)$")


def parse_number(text: str, unit: str = "") -> float | None:
    """Liest Zahlen wie '150', '3,25 k', '2.2kΩ', '17,5 mA', '1e-3', '4,7·10^3'."""
    if text is None:
        return None
    s = str(text).strip().replace("·", "*").replace("×", "*").replace("−", "-").replace("Ω", "").replace("ohm", "")
    head = re.match(r"^[-+]?[\d.,]+", s)
    if head:
        h = head.group(0)
        if "." in h and "," in h:  # 1.234,5 oder 1,234.5
            if h.rfind(",") > h.rfind("."):
                fixed = h.replace(".", "").replace(",", ".")
            else:
                fixed = h.replace(",", "")
            s = fixed + s[len(h):]
        elif re.fullmatch(r"[-+]?\d{1,3}(\.\d{3}){2,}", h):  # 1.000.000
            s = h.replace(".", "") + s[len(h):]
    m = _NUMBER_RE.match(s)
    if not m or not m.group(1) or not re.search(r"\d", m.group(1)):
        return None
    mantissa = m.group(1).replace(" ", "").replace(",", ".")
    try:
        value = float(mantissa)
    except ValueError:
        return None
    if m.group(2):
        value *= 10 ** int(m.group(2))
    rest = m.group(3).strip()
    clean_unit = unit.replace("Ω", "").strip()
    if not rest or (clean_unit and rest == clean_unit):
        return value
    if rest[0] in SI_PREFIX:
        after = rest[1:].strip()
        if not after or not clean_unit or after.startswith(clean_unit):
            value *= SI_PREFIX[rest[0]]
    return value


def format_si(value: float, unit: str = "") -> str:
    if value == 0 or not math.isfinite(value):
        return f"{value:g} {unit}".strip()
    exp = int(math.floor(math.log10(abs(value)) / 3) * 3)
    exp = max(-12, min(9, exp))
    prefixes = {-12: "p", -9: "n", -6: "µ", -3: "m", 0: "", 3: "k", 6: "M", 9: "G"}
    if unit in ("%", "°C", "K", "") or unit.startswith("°"):
        exp = 0
    scaled = value / (10 ** exp)
    text = f"{scaled:.4g}".replace(".", ",")
    return f"{text} {prefixes[exp]}{unit}".strip()


def grade_number(q: dict, answer: str) -> dict:
    value = parse_number(answer, q.get("unit", ""))
    expected = q["answer"]
    shown = " oder ".join(format_si(v, q.get("unit", "")) for v in expected)
    result = {"expected": shown, "parsed": None if value is None else format_si(value, q.get("unit", "")),
              "solution": q.get("solution", "")}
    if value is None:
        result.update(correct=False, suggested=1, message="Keine Zahl erkannt. Beispiele: 150, 3,25k, 17,5 mA, 1e-3")
        return result
    ok = False
    for exp in expected:
        tol = max(abs(exp) * q.get("tolerance", 0.02), q.get("abs_tolerance", 0.0))
        if abs(value - exp) <= tol or (exp == 0 and abs(value) <= max(tol, 1e-12)):
            ok = True
    near = False
    if not ok:
        for exp in expected:
            if exp != 0 and abs(value - exp) <= abs(exp) * 0.1:
                near = True
            for factor in (1e3, 1e-3, 1e6, 1e-6):
                if exp != 0 and abs(value * factor - exp) <= abs(exp) * max(q.get("tolerance", 0.02), 1e-9):
                    result["hint_prefix"] = "Der Zahlenwert stimmt – aber die Größenordnung (Vorsilbe) nicht."
    result.update(correct=ok, suggested=3 if ok else (2 if near else 1),
                  message="Richtig." if ok else ("Knapp daneben (innerhalb 10 %)." if near else "Leider falsch."))
    return result


def grade_mc(q: dict, answer) -> dict:
    chosen = sorted(set(int(a) for a in (answer or [])))
    correct = chosen == q["correct"]
    return {"correct": correct, "chosen": chosen, "correct_options": q["correct"], "suggested": 3 if correct else 1,
            "message": "Richtig." if correct else "Leider falsch."}


def grade_code(q: dict, code: str) -> dict:
    if not (code or "").strip():
        return {"correct": False, "suggested": 1, "message": "Kein Code eingegeben.", "run": None,
                "solution": q.get("solution", "")}
    run = run_code(q, code)
    if run["total"] == 0:
        return {"correct": None, "suggested": None, "message": run["message"], "run": run,
                "solution": q.get("solution", "")}
    ratio = run["passed"] / run["total"]
    suggested = 3 if run["ok"] else (2 if ratio >= 0.5 else 1)
    return {"correct": run["ok"], "suggested": suggested, "message": run["message"], "run": run,
            "solution": q.get("solution", "")}


def grade(q: dict, answer) -> dict:
    qtype = q["type"]
    if qtype == "mc":
        res = grade_mc(q, answer)
    elif qtype == "text":
        res = grade_text(q, str(answer or ""))
    elif qtype == "number":
        res = grade_number(q, str(answer or ""))
    else:
        res = grade_code(q, str(answer or ""))
    res["explanation"] = q.get("explanation", "")
    res["type"] = qtype
    return res
