"""The ontology: what exists in an allocator's world, how the things relate, and what a person may do to them.

The tables hold rows. The ontology says what the rows *are*: a Fund is run by a Manager, depends on a Person, is
described by Documents, and has Reported values and Statements that each rest on a line in a document. It has two halves:

* the nouns: object types, their properties and the links between them, plus interfaces that several types share
  (anything ``Evidenced`` carries its passages, its checks and who settled it);
* the verbs: actions a person may take on an object (each validated, logged with before and after, and kept as a
  test case), and functions that compute over objects in code.

Everything here is declared as data, so the API can serve the schema, the app can draw any object with its links and
its available actions, and an agent can be told exactly what exists and what it is allowed to do. Adding a type, a
link or an action is adding an entry here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db
from .taxonomy import BY_KEY, NOT_MENTIONED, SIGNALS


@dataclass(frozen=True)
class Prop:
    name: str
    type: str  # text | number | date | choice | passages | checks
    about: str = ""


@dataclass(frozen=True)
class ObjectType:
    name: str
    plural: str
    about: str
    model: Any
    title: Callable[[Any], str]
    props: tuple[Prop, ...]
    interfaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class LinkType:
    name: str
    source: str
    target: str
    many: bool
    about: str
    follow: Callable[[Session, Any], list]
    reverse: str = ""  # how the same link reads from the target's side


@dataclass(frozen=True)
class ActionType:
    name: str
    on: str
    about: str
    params: tuple[Prop, ...]
    available: Callable[[Any], bool]
    apply: Callable[[Session, Any, dict], None]
    state: Callable[[Any], dict]
    one_click: bool = True  # False when it needs input the object page cannot give (a merge needs the other fund)


@dataclass(frozen=True)
class FunctionType:
    name: str
    on: str
    about: str
    tool: str  # the query tool that computes it, in code


INTERFACES = {
    "Evidenced": "Carries the passages it rests on, the checks it passed or failed, and who settled it (checks, the second reviewer, or a person).",
    "Reviewable": "Can be held for a person, who accepts, corrects or rejects it.",
}

_EV = (Prop("quote", "passages", "the line it rests on, with its page"), Prop("checks", "checks", "each check and its result"),
       Prop("status", "choice", "accepted, needs_review or rejected"))


def _d(x):
    return x.isoformat() if hasattr(x, "isoformat") else x


OBJECTS: dict[str, ObjectType] = {o.name: o for o in (
    ObjectType("Manager", "Managers", "A firm that runs one or more funds.", db.Manager, lambda m: m.name, (Prop("name", "text"),)),
    ObjectType("Fund", "Funds", "A fund an allocator holds or is considering.", db.Fund, lambda f: f.name,
               (Prop("name", "text"), Prop("strategy", "text"), Prop("base_currency", "text"))),
    ObjectType("Person", "People", "A named individual at a manager.", db.Person, lambda p: p.name, (Prop("name", "text"),)),
    ObjectType("Document", "Documents", "One version of one file a manager sent.", db.Document, lambda d: d.name,
               (Prop("name", "text"), Prop("doc_type", "choice"), Prop("as_of_date", "date"), Prop("status", "choice"), Prop("page_count", "number"))),
    ObjectType("ReportedValue", "Reported values", "A number a document reports for a fund and period.", db.Fact,
               lambda f: f"{f.metric} {f.period_end}: {f.value_as_printed}",
               (Prop("metric", "choice"), Prop("period_end", "date"), Prop("value", "number"), Prop("value_as_printed", "text"),
                Prop("share_class", "text"), Prop("source_quote", "passages"), Prop("checks", "checks"), Prop("status", "choice")),
               ("Evidenced", "Reviewable")),
    ObjectType("Statement", "Statements", "A manager's answer to one trait question, in one document.", db.Signal,
               lambda g: f"{BY_KEY[g.key].label if g.key in BY_KEY else g.key}: {g.answer}" + (f" ({g.period_end:%b %Y})" if g.period_end else ""),
               (Prop("key", "choice", "the trait"), Prop("answer", "choice"), Prop("period_end", "date"), Prop("evidence", "passages"),
                Prop("settled_by", "choice"), *_EV), ("Evidenced", "Reviewable")),
    ObjectType("PersonMention", "Person mentions", "What one document says about one person.", db.PersonLink,
               lambda l: f"{l.person.name}: {l.relation.replace('_', ' ')}" + (f", {l.event}" if l.event != "none" else ""),
               (Prop("relation", "choice"), Prop("event", "choice"), Prop("role", "text"), Prop("period_end", "date"), *_EV), ("Evidenced",)),
    ObjectType("Rule", "Rules", "Guidance proposed for a trait or a metric, by the second reviewer or by a person settling a flag. "
               "It reaches the first reader only once approved; a rule that asks for a check is work for an engineer.", db.Lesson,
               lambda l: l.text[:80], (Prop("key", "choice", "the trait, or metric:<name> for numbers"), Prop("text", "text"),
                                       Prop("status", "choice"), Prop("source", "choice", "second_review or person_flag"),
                                       Prop("target", "choice", "guide (given to the reader) or check (to be written in code)"))),
    ObjectType("Flag", "Flags", "A person's report that a value or statement looks wrong. It holds the item until settled; "
               "settling corrects it, records the cause, keeps an eval case and may propose a rule.", db.Flag,
               lambda f: f"{f.object_type} {f.object_id}: {f.problem.replace('_', ' ')}",
               (Prop("problem", "choice"), Prop("note", "text"), Prop("suggested", "text"), Prop("status", "choice", "open or settled"),
                Prop("outcome", "choice", "corrected, removed or correct_as_is"), Prop("cause", "choice"),
                Prop("before", "text"), Prop("after", "text"))),
)}

# A Trait is defined in code (docintel/taxonomy.py), not stored: it is part of the schema, and listed with it.


def _all(s, model, *where):
    return list(s.scalars(select(model).where(*where)))


def _live_docs():
    """Documents that have not been replaced by a newer version of the same file."""
    return select(db.Document.id).where(db.Document.status != "superseded")


def _fund_statements(s, f) -> list:
    """A statement names its fund only when its letter covers several. Otherwise (fund_id empty) it is about every
    fund its document reports on, the same rule ``signals.signal_rows`` uses."""
    docs_of_fund = select(db.Fact.document_id).where(db.Fact.fund_id == f.id)
    return _all(s, db.Signal, db.Signal.status == "accepted", db.Signal.document_id.in_(_live_docs()),
                (db.Signal.fund_id == f.id) | (db.Signal.fund_id.is_(None) & db.Signal.document_id.in_(docs_of_fund)))


LINKS: tuple[LinkType, ...] = (
    LinkType("runs", "Manager", "Fund", True, "The funds a manager runs.", lambda s, m: _all(s, db.Fund, db.Fund.manager_id == m.id), "run by"),
    LinkType("run by", "Fund", "Manager", False, "The firm that runs the fund.",
             lambda s, f: _all(s, db.Manager, db.Manager.id == f.manager_id) if f.manager_id else []),
    LinkType("people", "Fund", "PersonMention", True, "Named people and what documents say about them.",
             lambda s, f: _all(s, db.PersonLink, db.PersonLink.fund_id == f.id, db.PersonLink.status == "accepted",
                               db.PersonLink.document_id.in_(_live_docs()))),
    LinkType("statements", "Fund", "Statement", True, "What the manager has said, trait by trait.", lambda s, f: _fund_statements(s, f)),
    LinkType("values", "Fund", "ReportedValue", True, "The numbers reported for the fund.",
             lambda s, f: _all(s, db.Fact, db.Fact.fund_id == f.id, db.Fact.status == "accepted")[:200]),
    LinkType("mentions", "Person", "PersonMention", True, "Every document line about this person.", lambda s, p: list(p.mentions)),
    LinkType("person", "PersonMention", "Person", False, "The person named.", lambda s, l: [l.person]),
    LinkType("about", "PersonMention", "Fund", False, "The fund the mention concerns.", lambda s, l: [l.fund] if l.fund else []),
    LinkType("said in", "PersonMention", "Document", False, "The document it was said in.", lambda s, l: [l.document]),
    LinkType("said in", "Statement", "Document", False, "The document it was said in.", lambda s, g: [g.document]),
    LinkType("about", "Statement", "Fund", False, "The fund it concerns.", lambda s, g: [g.fund] if g.fund else []),
    LinkType("reported in", "ReportedValue", "Document", False, "The document that reports it.", lambda s, f: [f.document]),
    LinkType("of", "ReportedValue", "Fund", False, "The fund it belongs to.", lambda s, f: [f.fund]),
    LinkType("statements", "Document", "Statement", True, "The statements read from this document.", lambda s, d: list(d.signals)),
    LinkType("values", "Document", "ReportedValue", True, "The numbers read from this document.", lambda s, d: list(d.facts)[:200]),
    LinkType("flags", "ReportedValue", "Flag", True, "Issues people raised about this value.",
             lambda s, f: _all(s, db.Flag, db.Flag.object_type == "ReportedValue", db.Flag.object_id == f.id)),
    LinkType("flags", "Statement", "Flag", True, "Issues people raised about this statement.",
             lambda s, g: _all(s, db.Flag, db.Flag.object_type == "Statement", db.Flag.object_id == g.id)),
    LinkType("on", "Flag", "ReportedValue", False, "The value flagged.",
             lambda s, x: _all(s, db.Fact, db.Fact.id == x.object_id) if x.object_type == "ReportedValue" else []),
    LinkType("on", "Flag", "Statement", False, "The statement flagged.",
             lambda s, x: _all(s, db.Signal, db.Signal.id == x.object_id) if x.object_type == "Statement" else []),
    LinkType("proposed", "Flag", "Rule", False, "The rule settling it proposed.",
             lambda s, x: _all(s, db.Lesson, db.Lesson.id == x.lesson_id) if x.lesson_id else []),
)


# --------------------------------------------------------------------------- #
# Actions: the only way a person changes an object
# --------------------------------------------------------------------------- #

class ActionRefused(ValueError):
    pass


def _held(o) -> bool:
    return o.status == "needs_review"


def _stmt_state(g) -> dict:
    return {"answer": g.answer, "status": g.status, "settled_by": g.settled_by}


def _accept_statement(s, g, p):
    if p.get("answer") is not None:
        if p["answer"] not in BY_KEY[g.key].allowed:
            raise ActionRefused("answer not allowed for this question")
        g.answer = p["answer"]
    # A confirmed "not mentioned" is no statement at all, so it is closed rather than shown.
    g.status = "rejected" if g.answer == NOT_MENTIONED else "accepted"
    g.settled_by, g.reviewed_by_human = "person", True


def _reject_statement(s, g, p):
    g.status, g.reviewed_by_human = "rejected", True


def _value_state(f) -> dict:
    return {"value": f.value, "text_value": f.text_value, "status": f.status}


def _accept_value(s, f, p):
    from .schemas import METRICS

    if p.get("text") is not None and METRICS[f.metric].allowed:
        if p["text"] not in METRICS[f.metric].allowed:
            raise ActionRefused("value not allowed for this metric")
        f.text_value = p["text"]
    elif p.get("entered") not in (None, "") or p.get("value") is not None:
        from .normalize import parse_entered

        try:
            v = parse_entered(f.metric, p["entered"]) if p.get("entered") not in (None, "") else float(p["value"])
        except (TypeError, ValueError):
            raise ActionRefused(f"could not read a number from {p.get('entered')!r}")
        spec = METRICS[f.metric]
        if (spec.lower is not None and v < spec.lower) or (spec.upper is not None and v > spec.upper):
            raise ActionRefused(f"{p.get('entered') or v} is outside the plausible range for {f.metric.replace('_', ' ')}")
        f.value = v
    f.status, f.reviewed_by_human = "accepted", True


def _reject_value(s, f, p):
    f.status, f.reviewed_by_human = "rejected", True


def _merge_fund(s, f, p):
    from .normalize import merge_funds

    into = p.get("into")
    if into is None or int(into) == f.id or s.get(db.Fund, int(into)) is None:
        raise ActionRefused("name a different, existing fund to merge into")
    merge_funds(s, int(into), f.id)


def _rule(status):
    def apply(s, l, p):
        l.status = status
    return apply


def _flag(type_name):
    def apply(s, o, p):
        from . import feedback

        try:
            feedback.raise_flag(s, type_name, o, p)
        except feedback.FlagRefused as e:
            raise ActionRefused(str(e))
    return apply


def _settle_flag(s, f, p):
    from . import feedback

    try:
        feedback.settle(s, f, p, actor=p.get("_actor", "person"))
    except feedback.FlagRefused as e:
        raise ActionRefused(str(e))


def _flag_state(f) -> dict:
    return {"status": f.status, "outcome": f.outcome, "cause": f.cause, "after": f.after, "lesson_id": f.lesson_id}


ACTIONS: dict[str, ActionType] = {a.name: a for a in (
    ActionType("accept_statement", "Statement", "Accept a held statement, optionally with a corrected answer from the question's list.",
               (Prop("answer", "choice", "a corrected answer; omit to accept as read"),), _held, _accept_statement, _stmt_state),
    ActionType("reject_statement", "Statement", "Reject a held statement. It never reaches the profile.", (), _held, _reject_statement, _stmt_state),
    ActionType("accept_value", "ReportedValue", "Accept a held number, optionally corrected.",
               (Prop("entered", "text", "the corrected figure as the app shows it, e.g. 1.5%"), Prop("value", "number", "the stored form"),
                Prop("text", "choice")), _held, _accept_value, _value_state),
    ActionType("reject_value", "ReportedValue", "Reject a held number. It never reaches the table.", (), _held, _reject_value, _value_state),
    ActionType("merge_fund", "Fund", "Fold this fund into another: its names, values, statements and people move there, and the names stay as aliases.",
               (Prop("into", "number", "the fund to keep"),), lambda f: True, _merge_fund, lambda f: {"name": f.name}, one_click=False),
    ActionType("approve_rule", "Rule", "Approve a proposed rule. From the next document on, the first reader is given it.",
               (), lambda l: l.status == "proposed", _rule("approved"), lambda l: {"status": l.status}),
    ActionType("reject_rule", "Rule", "Reject a proposed rule. The reader never sees it.",
               (), lambda l: l.status == "proposed", _rule("rejected"), lambda l: {"status": l.status}),
    ActionType("flag_value", "ReportedValue", "Report that an accepted value looks wrong. It is held until the flag is settled.",
               (Prop("problem", "choice"), Prop("note", "text"), Prop("suggested", "text", "what it should be, as shown in the app")),
               lambda f: f.status == "accepted", _flag("ReportedValue"), _value_state),
    ActionType("flag_statement", "Statement", "Report that an accepted statement looks wrong. It is held until the flag is settled.",
               (Prop("problem", "choice"), Prop("note", "text"), Prop("suggested", "choice", "the answer it should be")),
               lambda g: g.status == "accepted", _flag("Statement"), _stmt_state),
    ActionType("settle_flag", "Flag", "Settle a flag: correct, remove or keep the item (each through its own action, logged), "
               "record the cause, keep the decision as an eval case, and optionally propose a rule for a person to approve.",
               (Prop("outcome", "choice", "corrected, removed or correct_as_is"), Prop("corrected", "text", "the right value or answer"),
                Prop("cause", "choice", "reading, checks, source, setup or not_an_error"),
                Prop("rule", "text", "for a reading or checks cause: the rule that would stop it happening again")),
               lambda f: f.status == "open", _settle_flag, _flag_state),
)}

FUNCTIONS: tuple[FunctionType, ...] = (
    FunctionType("compound_return", "Fund", "Return over any window, compounded in code from stored monthly returns.", "compound_return"),
    FunctionType("scorecard", "Fund", "Volatility, Sharpe and drawdown computed from stored returns.", "fund_scorecard"),
    FunctionType("reported_vs_computed", "Fund", "The manager's own risk figures beside the same figures recomputed.", "reported_vs_computed"),
    FunctionType("correlation", "Fund", "Correlation between funds over a common window.", "correlation"),
    FunctionType("statements_across_managers", "Statement", "Who said what, counted in code from accepted statements.", "manager_statements"),
)


def apply_action(s: Session, name: str, object_id: int, params: dict | None = None, actor: str = "reviewer") -> dict:
    """Take an action on an object. Refused unless it is declared, available in the object's state and valid; always logged."""
    a = ACTIONS.get(name)
    if a is None:
        raise ActionRefused(f"no action '{name}'")
    obj = s.get(OBJECTS[a.on].model, object_id)
    if obj is None:
        raise LookupError(f"no {a.on} {object_id}")
    if not a.available(obj):
        raise ActionRefused(f"{name} is not available: this {a.on} is not waiting for it")
    before = a.state(obj)
    a.apply(s, obj, {**(params or {}), "_actor": actor})
    after = a.state(obj)
    s.add(db.ActionLog(action=name, object_type=a.on, object_id=object_id, actor=actor, params=params or {}, before=before, after=after))
    return {"before": before, "after": after}


# --------------------------------------------------------------------------- #
# Reading the ontology
# --------------------------------------------------------------------------- #

def schema() -> dict:
    """The whole ontology as data: for the app, for documentation, and for telling an agent what exists and what it may do."""
    return {
        "objects": [{"name": o.name, "plural": o.plural, "about": o.about, "interfaces": list(o.interfaces),
                     "properties": [{"name": p.name, "type": p.type, "about": p.about} for p in o.props]} for o in OBJECTS.values()],
        "interfaces": INTERFACES,
        "links": [{"name": l.name, "from": l.source, "to": l.target, "many": l.many, "about": l.about} for l in LINKS],
        "actions": [{"name": a.name, "on": a.on, "about": a.about, "params": [{"name": p.name, "type": p.type, "about": p.about} for p in a.params]}
                    for a in ACTIONS.values()],
        "functions": [{"name": f.name, "on": f.on, "about": f.about, "tool": f.tool} for f in FUNCTIONS],
        "traits": [{"key": t.key, "category": t.group, "label": t.label, "question": t.question, "answers": list(t.allowed),
                    "raises_alert_on": list(t.alert_on)} for t in SIGNALS],
    }


def state(type_name: str, obj) -> str:
    """One word a drawing can colour by: held or rejected for anything reviewable, what happened to a person in a
    mention, open for a flag. Empty when there is nothing to say."""
    if type_name == "PersonMention":
        return obj.event if obj.event != "none" else ("key_person" if obj.relation == "key_person" else "")
    if type_name == "Flag":
        return "open" if obj.status == "open" else ""
    if type_name == "Rule":
        return "proposed" if obj.status == "proposed" else ""
    st = getattr(obj, "status", None) if "Reviewable" in OBJECTS[type_name].interfaces else None
    return {"needs_review": "held", "rejected": "rejected"}.get(st or "", "")


def ref(type_name: str, obj) -> dict:
    return {"type": type_name, "id": obj.id, "title": OBJECTS[type_name].title(obj), "state": state(type_name, obj)}


def counts(s: Session) -> dict:
    """How many objects of each type exist now, so the map can draw the model at the weight the data gives it."""
    from sqlalchemy import func

    out = {name: s.scalar(select(func.count()).select_from(o.model)) or 0 for name, o in OBJECTS.items()}
    out["Trait"] = len(SIGNALS)
    return out


def get_object(s: Session, type_name: str, object_id: int) -> dict | None:
    """One object as the ontology sees it: its properties, what it links to, what may be done to it, and what was done."""
    o = OBJECTS.get(type_name)
    obj = s.get(o.model, object_id) if o else None
    if obj is None:
        return None
    links = {}
    for l in LINKS:
        if l.source == type_name:
            links[l.name] = [ref(l.target, x) for x in l.follow(s, obj)]
    history = [{"action": h.action, "actor": h.actor, "at": h.at, "before": h.before, "after": h.after}
               for h in s.scalars(select(db.ActionLog).where(db.ActionLog.object_type == type_name, db.ActionLog.object_id == object_id)
                                  .order_by(db.ActionLog.id))]
    return {**ref(type_name, obj), "interfaces": list(o.interfaces),
            "properties": {p.name: _d(getattr(obj, p.name, None)) for p in o.props},
            "links": links,
            "actions": [a.name for a in ACTIONS.values() if a.on == type_name and a.one_click and a.available(obj)],
            "functions": [f.name for f in FUNCTIONS if f.on == type_name],
            "history": history}


def list_objects(s: Session, type_name: str, limit: int = 200) -> list[dict]:
    o = OBJECTS[type_name]
    return [ref(type_name, x) for x in s.scalars(select(o.model).limit(limit))]


def key_person_exposure(s: Session) -> list[dict]:
    """A question only links can answer: which funds depend on a named person, and has anything happened to them?"""
    out = []
    for l in s.scalars(select(db.PersonLink).where(db.PersonLink.status == "accepted", db.PersonLink.document_id.in_(_live_docs()))):
        if l.relation == "key_person" or l.event in ("departed", "joined", "promoted"):
            out.append({"mention_id": l.id, "person_id": l.person_id, "fund_id": l.fund_id, "person": l.person.name, "fund": l.fund.name if l.fund else None, "relation": l.relation, "event": l.event,
                        "role": l.role, "period": _d(l.period_end), "document": l.document.name, "quote": l.quote, "page": l.page})
    return sorted(out, key=lambda r: (r["event"] != "departed", r["fund"] or "", r["person"]))


def graph(s: Session) -> dict:
    """Every object at once, as nodes and links, for drawing the whole portfolio as one graph.

    Reported values are bundled, one node per fund, since a fund holds hundreds and the shape matters more than each.
    Traits are included as hubs, so statements from different managers that answer the same question pull together."""
    from sqlalchemy import func

    nodes, links = [], []

    def node(type_name, obj_id, title, state="", size=1, key=None, quote=None, page=None):
        k = key or f"{type_name}:{obj_id}"
        nodes.append({"id": k, "type": type_name, "obj": obj_id, "title": title, "state": state, "size": size, "quote": quote, "page": page})
        return k

    live = set(s.scalars(_live_docs()))
    for m in s.scalars(select(db.Manager)):
        node("Manager", m.id, m.name)
    for f in s.scalars(select(db.Fund)):
        node("Fund", f.id, f.name)
        if f.manager_id:
            links.append({"source": f"Manager:{f.manager_id}", "target": f"Fund:{f.id}", "name": "runs"})
    for t in SIGNALS:
        node("Trait", 0, t.label, key=f"Trait:{t.key}")
    for d in s.scalars(select(db.Document).where(db.Document.id.in_(live))):
        node("Document", d.id, d.name)
    fund_docs = s.execute(select(db.Fact.fund_id, db.Fact.document_id, func.count()).where(db.Fact.document_id.in_(live))
                          .group_by(db.Fact.fund_id, db.Fact.document_id)).all()
    per_fund: dict[int, int] = {}
    for fid, did, n in fund_docs:
        per_fund[fid] = per_fund.get(fid, 0) + n
        links.append({"source": f"Document:{did}", "target": f"Values:{fid}", "name": "reports"})
    for fid, n in per_fund.items():
        node("ReportedValue", fid, f"{n} reported values", size=n, key=f"Values:{fid}")
        links.append({"source": f"Values:{fid}", "target": f"Fund:{fid}", "name": "of"})
    for g in s.scalars(select(db.Signal).where(db.Signal.document_id.in_(live), db.Signal.status != "rejected")):
        if g.answer == NOT_MENTIONED:
            continue
        k = node("Statement", g.id, OBJECTS["Statement"].title(g), state("Statement", g), quote=g.quote, page=g.page)
        links.append({"source": k, "target": f"Document:{g.document_id}", "name": "said in"})
        if g.key in BY_KEY:
            links.append({"source": k, "target": f"Trait:{g.key}", "name": "answers"})
    people = set()
    for l in s.scalars(select(db.PersonLink).where(db.PersonLink.status == "accepted", db.PersonLink.document_id.in_(live))):
        if l.person_id not in people:
            people.add(l.person_id)
            node("Person", l.person_id, l.person.name)
        k = node("PersonMention", l.id, OBJECTS["PersonMention"].title(l), state("PersonMention", l), quote=l.quote, page=l.page)
        links += [{"source": f"Person:{l.person_id}", "target": k, "name": "mentioned"},
                  {"source": k, "target": f"Document:{l.document_id}", "name": "said in"}]
        if l.fund_id:
            links.append({"source": k, "target": f"Fund:{l.fund_id}", "name": "about"})
    ids = {n["id"] for n in nodes}
    links = [l for l in links if l["source"] in ids and l["target"] in ids]
    linked = {l["source"] for l in links} | {l["target"] for l in links}
    return {"nodes": [n for n in nodes if n["id"] in linked], "links": links}
