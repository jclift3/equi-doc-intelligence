"""Feedback from the people who use the data: flag it, correct it, find the cause, and learn from it.

A person who sees a wrong number or a wrong statement flags it. From there:

1. The item is held at once: it leaves answers, statistics and alerts until someone settles the flag.
2. Code traces the cause: the line the item rests on, the checks it passed, the run and the stored model calls that
   produced it (each replayable), a first guess at what went wrong, and every other stored item with the same pattern,
   which is where the same mistake would be if it is systematic.
3. A person settles it: corrected, removed, or correct as it was. The change goes through the ontology's actions, so
   it is logged with before and after, and the decision is kept as an eval case.
4. If the cause could repeat, settling proposes a rule: a note for the first reader's guide (statements, or numbers of
   one metric) or a request for a new check in code. A proposed rule changes nothing until a person approves it, and
   the eval case is how we see whether it helped.

Every state change here happens inside an action declared in ``docintel/ontology.py``.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db
from .normalize import format_value, parse_number
from .schemas import METRICS, MetricKind
from .taxonomy import BY_KEY, NOT_MENTIONED

PROBLEMS = {
    "ReportedValue": {
        "wrong_value": "The number is wrong",
        "wrong_period": "Right number, wrong month or date",
        "wrong_fund": "Belongs to another fund or share class",
        "not_in_document": "The document doesn't say this",
        "other": "Something else",
    },
    "Statement": {
        "wrong_answer": "The answer is wrong",
        "not_supported": "The passages don't support it",
        "wrong_fund": "It is about another fund",
        "missed_context": "Misses context elsewhere in the document",
        "other": "Something else",
    },
}

CAUSES = {
    "reading": "The reader got it wrong. Its guide can be taught.",
    "checks": "A check should have caught it. A new check is needed in code.",
    "source": "The document itself is wrong or unclear. Nothing to learn; raise it with the manager.",
    "setup": "Fund names or share classes were matched wrongly.",
    "not_an_error": "On a closer look the stored item was right.",
}
LEARNABLE = {"reading": "guide", "checks": "check"}  # causes that can propose a rule, and what the rule changes
OUTCOMES = ("corrected", "removed", "correct_as_is")
FLAG_CHECK = "flagged_by_person"


class FlagRefused(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc)


def open_flag(s: Session, object_type: str, object_id: int) -> db.Flag | None:
    return s.scalar(select(db.Flag).where(db.Flag.object_type == object_type, db.Flag.object_id == object_id,
                                          db.Flag.status == "open"))


def shown(object_type: str, obj) -> str:
    if object_type == "ReportedValue":
        return format_value(obj.metric, obj.value, obj.text_value)
    return obj.answer


# --------------------------------------------------------------------------- #
# Raising a flag (called from the flag_value / flag_statement actions)
# --------------------------------------------------------------------------- #

def raise_flag(s: Session, object_type: str, obj, p: dict, actor: str = "person") -> db.Flag:
    problem = p.get("problem") or "other"
    if problem not in PROBLEMS[object_type]:
        raise FlagRefused(f"problem must be one of: {', '.join(PROBLEMS[object_type])}")
    if open_flag(s, object_type, obj.id):
        raise FlagRefused("this item already has an open flag")
    note = (p.get("note") or "").strip()[:2000] or None
    f = db.Flag(object_type=object_type, object_id=obj.id, document_id=obj.document_id, problem=problem, note=note,
                suggested=(str(p["suggested"]).strip()[:256] or None) if p.get("suggested") is not None else None,
                prior_status=obj.status, before=shown(object_type, obj), raised_by=actor)
    s.add(f)
    detail = f"Flagged by a person: {PROBLEMS[object_type][problem].lower()}." + (f" {note}" if note else "")
    obj.checks = {**(obj.checks or {}), FLAG_CHECK: {"ok": False, "detail": detail}}
    obj.status = "needs_review"
    s.flush()
    return f


# --------------------------------------------------------------------------- #
# Tracing the cause (read-only, all in code)
# --------------------------------------------------------------------------- #

def read_correction(metric: str, text: str) -> float | None:
    """A correction typed the way the app shows the value: returns and rates in percent ("-1.23" or "-1.23%"), the rest
    as shown. Returns the stored form, so a person never has to know that 1.5% is kept as 0.015."""
    v = parse_number(text)
    if v is None:
        return None
    return v / 100.0 if METRICS[metric].kind in (MetricKind.RETURN, MetricKind.RATE) else v


def _shape(printed: str) -> str:
    """The layout of a printed number, digits blanked: "(1.23)%" and "(4.56)%" share a shape."""
    return re.sub(r"\d+", "9", printed or "")


def _guess(flag: db.Flag, obj) -> dict:
    """A first guess at the cause, from what code can see. A person decides; this is where to look first."""
    if flag.object_type == "Statement":
        if flag.problem == "not_supported":
            return {"cause": "checks", "why": "The passages passed the checks but do not support the answer: the judge let it through."}
        if flag.problem == "wrong_fund":
            return {"cause": "setup", "why": "The statement was tied to the wrong fund."}
        return {"cause": "reading", "why": "The reader answered the question differently from how a person reads the passage: "
                                           "the question's guide may need a note."}
    if flag.problem == "wrong_fund":
        return {"cause": "setup", "why": "The value was matched to the wrong fund or share class."}
    if flag.problem == "not_in_document":
        return {"cause": "checks", "why": "The value is stored, but the person cannot find it in the document: "
                                          "the quote check should have stopped it."}
    want = read_correction(obj.metric, flag.suggested) if flag.suggested and not METRICS[obj.metric].allowed else None
    quote = obj.source_quote or ""
    if want is not None and obj.value:
        ratio = want / obj.value if obj.value else None
        if ratio and any(abs(ratio - k) < 1e-6 * max(1, k) for k in (100, 0.01, 10_000, 1e-4)):
            return {"cause": "reading", "why": "The correction differs from the stored value by a factor of 100 or 10,000: "
                                               "a unit was read wrongly (percent, decimal or basis points)."}
        if abs(want + obj.value) < 1e-12:
            return {"cause": "reading", "why": "The correction has the opposite sign: a negative in brackets or a minus sign was missed."}
    if flag.suggested:
        typed = parse_number(flag.suggested)
        printed = [parse_number(x) for x in re.findall(r"\(?[-−–]?\d[\d,.]*\)?%?", quote)]
        if typed is not None and any(x is not None and abs(abs(x) - abs(typed)) < 1e-9 for x in printed):
            return {"cause": "reading", "why": "The corrected number is printed in the quoted line itself: the wrong number was "
                                               "taken from the right line (often a neighbouring column)."}
    if flag.problem == "wrong_period":
        return {"cause": "reading", "why": "The number is right but dated wrongly: a column or as-of date was misread."}
    return {"cause": "source", "why": "The stored value is what the quoted line prints. If it is still wrong, the document may "
                                      "be wrong or a later document may correct it."}


def _same_pattern(s: Session, flag: db.Flag, obj, limit: int = 6) -> dict:
    """Where the same mistake would be, if it is systematic: every other accepted item with the same pattern."""
    if flag.object_type == "ReportedValue":
        rows = [f for f in s.scalars(select(db.Fact).where(db.Fact.metric == obj.metric, db.Fact.status == "accepted",
                                                         db.Fact.id != obj.id))
                if _shape(f.value_as_printed) == _shape(obj.value_as_printed)]
        about = f"other accepted {METRICS[obj.metric].label.lower()} values printed like “{obj.value_as_printed}”"
        ex = [{"type": "ReportedValue", "id": f.id, "fund": f.fund.name, "period": f.period_end.isoformat(),
               "shown": format_value(f.metric, f.value, f.text_value), "document": f.document.name} for f in rows[:limit]]
    else:
        rows = list(s.scalars(select(db.Signal).where(db.Signal.key == obj.key, db.Signal.answer == obj.answer,
                                                      db.Signal.status == "accepted", db.Signal.id != obj.id)))
        spec = BY_KEY.get(obj.key)
        about = f"other accepted answers “{obj.answer}” to “{spec.label if spec else obj.key}”"
        ex = [{"type": "Statement", "id": g.id, "fund": g.fund.name if g.fund else "", "period": g.period_end.isoformat() if g.period_end else "",
               "shown": g.answer, "document": g.document.name} for g in rows[:limit]]
    return {"count": len(rows), "about": about, "examples": ex}


def rule_key(flag: db.Flag, obj) -> str:
    return f"metric:{obj.metric}" if flag.object_type == "ReportedValue" else obj.key


def trace(s: Session, flag: db.Flag) -> dict:
    """Everything a person needs to find the cause of a flagged item, gathered in code."""
    model = db.Fact if flag.object_type == "ReportedValue" else db.Signal
    obj = s.get(model, flag.object_id)
    if obj is None:
        return {"gone": True}
    doc = obj.document
    if flag.object_type == "ReportedValue":
        item = {"fund": obj.fund.name, "share_class": obj.share_class or "", "label": METRICS[obj.metric].label,
                "period": obj.period_end.isoformat(), "shown": shown("ReportedValue", obj), "printed": obj.value_as_printed,
                "passages": [{"quote": obj.source_quote, "page": obj.page}], "allowed": list(METRICS[obj.metric].allowed or []) or None,
                "kind": METRICS[obj.metric].kind.value}
        steps = ("extract", "escalate", "csv_mapping")
    else:
        spec = BY_KEY.get(obj.key)
        item = {"fund": obj.fund.name if obj.fund else "", "label": spec.label if spec else obj.key,
                "question": spec.question if spec else "", "period": obj.period_end.isoformat() if obj.period_end else "",
                "shown": obj.answer, "allowed": list(spec.allowed) if spec else None,
                "passages": [e for e in (obj.evidence or []) if e.get("source") != "keyword"] or [{"quote": obj.quote, "page": obj.page}]}
        steps = ("signals", "signals_judge", "signals_review")
    run = s.scalar(select(db.ExtractionRun).where(db.ExtractionRun.document_id == doc.id, db.ExtractionRun.step.in_(steps))
                   .order_by(db.ExtractionRun.id.desc()).limit(1))
    calls = []
    if run and run.trace_id:
        calls = [{"id": c.id, "step": c.step, "status": c.status} for c in
                 s.scalars(select(db.ModelCall).where(db.ModelCall.trace_id == run.trace_id).order_by(db.ModelCall.id))]
    key = rule_key(flag, obj)
    rules = [{"id": l.id, "text": l.text, "status": l.status, "target": l.target or "guide"}
             for l in s.scalars(select(db.Lesson).where(db.Lesson.key == key, db.Lesson.status != "rejected").order_by(db.Lesson.id))]
    return {
        "item": {**item, "status": obj.status, "document": doc.name, "document_id": doc.id,
                 "checks": [{"check": k, "ok": v.get("ok", True), "detail": v.get("detail", "")} for k, v in (obj.checks or {}).items()]},
        "run": None if run is None else {"step": run.step, "prompt_version": run.prompt_version, "trace_id": run.trace_id,
                                         "at": run.started_at.isoformat() if run.started_at else None},
        "calls": calls,
        "guess": _guess(flag, obj),
        "same_pattern": _same_pattern(s, flag, obj),
        "rule_key": key,
        "rules": rules,
    }


# --------------------------------------------------------------------------- #
# Settling (called from the settle_flag action)
# --------------------------------------------------------------------------- #

def keep_as_eval_case(s: Session, kind: str, doc, key: str, proposed, expected, decision: str, checks: dict | None, quote,
                      decided_by: str = "reviewer", why: str | None = None) -> db.EvalCase:
    """A person's decision is a label. Keep it, with the trace of the run that produced the item, as a test case."""
    tid = s.scalar(select(db.TraceEvent.trace_id).where(db.TraceEvent.document_id == doc.id).order_by(db.TraceEvent.id.desc()).limit(1))
    failed = "; ".join(f"{k}: {v.get('detail', '')}" for k, v in (checks or {}).items() if isinstance(v, dict) and not v.get("ok", True))
    c = db.EvalCase(kind=kind, document_name=doc.name, content_hash=doc.content_hash, key=key,
                    proposed=None if proposed is None else str(proposed), expected=None if expected is None else str(expected),
                    decision=decision, reason_held=why or failed or None, quote=quote, trace_id=tid, decided_by=decided_by)
    s.add(c)
    s.flush()
    return c


def settle(s: Session, flag: db.Flag, p: dict, actor: str = "person") -> None:
    from .ontology import apply_action

    outcome, cause = p.get("outcome"), p.get("cause")
    if outcome not in OUTCOMES:
        raise FlagRefused(f"outcome must be one of: {', '.join(OUTCOMES)}")
    if outcome == "correct_as_is":
        cause = "not_an_error"
    if cause not in CAUSES:
        raise FlagRefused(f"cause must be one of: {', '.join(CAUSES)}")
    rule = (p.get("rule") or "").strip()
    if rule and cause not in LEARNABLE:
        raise FlagRefused("only a reading or a checks cause can propose a rule")

    is_value = flag.object_type == "ReportedValue"
    obj = s.get(db.Fact if is_value else db.Signal, flag.object_id)
    if obj is None:
        raise FlagRefused("the flagged item no longer exists")
    noun = "value" if is_value else "statement"
    before = shown(flag.object_type, obj)
    stored_before = (obj.text_value if METRICS[obj.metric].allowed else obj.value) if is_value else obj.answer

    # The flag's own check is closed either way; the item's other checks are untouched.
    checks = dict(obj.checks or {})
    checks.pop(FLAG_CHECK, None)
    obj.checks = checks
    if outcome == "removed":
        apply_action(s, f"reject_{noun}", obj.id, {}, actor=actor)
    elif outcome == "corrected":
        corrected = p.get("corrected")
        if corrected in (None, ""):
            raise FlagRefused("a correction needs the corrected value")
        if is_value and not METRICS[obj.metric].allowed:
            v = read_correction(obj.metric, str(corrected))
            if v is None:
                raise FlagRefused("the correction is not a number")
            apply_action(s, "accept_value", obj.id, {"value": v}, actor=actor)
        else:
            apply_action(s, f"accept_{noun}", obj.id, {"text" if is_value else "answer": str(corrected)}, actor=actor)
    elif flag.prior_status == "accepted":
        apply_action(s, f"accept_{noun}", obj.id, {}, actor=actor)
    after = None if outcome == "removed" else shown(flag.object_type, obj)
    if outcome == "corrected" and after == before:
        raise FlagRefused("the correction is the same as the stored value; settle it as correct instead")
    obj.checks = {**(obj.checks or {}), FLAG_CHECK: {"ok": True, "detail": f"Flagged by a person and settled: {outcome.replace('_', ' ')}"
                                                     + (f", {before} → {after}" if outcome == "corrected" else "") + f". Cause: {cause.replace('_', ' ')}."}}

    why = f"flagged by a person ({flag.problem.replace('_', ' ')})" + (f": {flag.note}" if flag.note else "") + f"; cause: {cause}"
    if is_value:
        key = f"{obj.fund.name}|{obj.metric}|{obj.period_end}"
        exp = None if outcome == "removed" else (obj.text_value if METRICS[obj.metric].allowed else obj.value)
        case = keep_as_eval_case(s, "fact", obj.document, key, stored_before, exp,
                                 {"corrected": "corrected", "removed": "rejected", "correct_as_is": "accepted"}[outcome],
                                 None, obj.source_quote, decided_by="person (flag)", why=why)
    else:
        case = keep_as_eval_case(s, "signal", obj.document, obj.key, stored_before, NOT_MENTIONED if outcome == "removed" else obj.answer,
                                 {"corrected": "corrected", "removed": "rejected", "correct_as_is": "accepted"}[outcome],
                                 None, obj.quote, decided_by="person (flag)", why=why)

    lesson = None
    if rule:
        lesson = db.Lesson(key=rule_key(flag, obj), text=rule[:400], document_name=obj.document.name, status="proposed",
                           source="person_flag", target=LEARNABLE[cause], flag_id=flag.id)
        s.add(lesson)
        s.flush()

    flag.status, flag.outcome, flag.cause, flag.after = "settled", outcome, cause, after
    flag.eval_case_id, flag.lesson_id = case.id, lesson.id if lesson else None
    flag.settled_by, flag.settled_at = actor, _now()


# --------------------------------------------------------------------------- #
# What approved rules change
# --------------------------------------------------------------------------- #

def extraction_notes(s: Session) -> list[str]:
    """Approved guide notes for numbers, one line each, for the first reader of numbers."""
    out = []
    for l in s.scalars(select(db.Lesson).where(db.Lesson.status == "approved", db.Lesson.key.like("metric:%"),
                                               (db.Lesson.target.is_(None)) | (db.Lesson.target == "guide")).order_by(db.Lesson.id)):
        out.append(f"{l.key.split(':', 1)[1]}: {l.text}")
    return out


def summary(s: Session) -> dict:
    flags = list(s.scalars(select(db.Flag)))
    settled = [f for f in flags if f.status == "settled"]
    return {"open": sum(f.status == "open" for f in flags), "settled": len(settled),
            "by_cause": {c: sum(f.cause == c for f in settled) for c in CAUSES},
            "rules_proposed": sum(f.lesson_id is not None for f in settled)}
