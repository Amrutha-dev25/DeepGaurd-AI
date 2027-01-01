"""The rules investigator: a deterministic planner. It is not an AI and no model is involved.

It is the baseline that a local model has to beat (Stage B), and it takes over if that model
fails. The same briefing always gives the same decision, and it remembers nothing itself.

It names no tool. What a tool can answer comes from the claim policy, so the choice of the next
step follows from the open objectives, from what earlier steps showed, and from what is usable.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from app.investigation.embedded import STATEMENTS, Lookup, camera
from app.investigation.investigators import claims
from app.investigation.investigators.base import (
    Briefing,
    Decision,
    EvidenceSeen,
    Finish,
    NewFinding,
    NewPlan,
    OpenTools,
    ToolLine,
    UseTool,
)
from app.investigation.models import (
    ActionStatus,
    Actor,
    ClaimStatus,
    Comparison,
    EvidenceLink,
    EvidenceStrength,
    FromEvidence,
    FromFact,
    FromStatement,
    InputMode,
    Objective,
    PlanStep,
    PropertyCheck,
    Relation,
    WeighedEvidence,
)
from app.investigation.models import (
    ObjectiveKind as Kind,
)
from app.investigation.policy import (
    CONSISTENCY_ONLY,
    POLICY,
    Item,
    Reading,
    allowed_statuses,
    compare,
)

# ── Objectives from the user's words ─────────────────────────────────

_ANY_EDIT = (Kind.EDITING_SOFTWARE, Kind.RESAVING, Kind.FILE_STRUCTURE, Kind.LOCAL_DUPLICATION, Kind.VIDEO_CONTINUITY)
_WORDS: tuple[tuple[str, tuple[Kind, ...]], ...] = (
    (r"un-?edited|edit(s|ed|ing)?|original|untouched|unaltered|straight (from|out of)|direct(ly)? from|raw|photoshop\w*|"
     r"manipulat\w*|tamper\w*|alter(ed|ing|ation)?|doctored|modif\w*|changed|retouch\w*|suspicious|fake|real|genuine|authentic",
     _ANY_EDIT),
    (r"ai|artificial intelligence|generated|synthetic|deep ?fakes?|midjourney|dall-?e|fake|real", (Kind.PROVENANCE_MARK,)),
    (r"dates?|dated|metadata|exif|timestamps?|(19|20)\d\d|january|february|march|april|june|july|august|september|"
     r"october|november|december|yesterday|today", (Kind.METADATA_CONSISTENCY,)),
    (r"cop(y|ied|ies)|clon(e|ed|ing)|duplicat\w*|repeated|appears twice", (Kind.LOCAL_DUPLICATION,)),
    (r"cuts?|uncut|one take|single take|continuous|unbroken|splic\w*|freezes?|frozen|loop(s|ed)?", (Kind.VIDEO_CONTINUITY,)),
    (r"re-?sav\w*|compress\w*|screenshot|whatsapp|forwarded|thumbnail|preview", (Kind.RESAVING,)),
    (r"structure|hidden|appended|corrupt\w*|extra data", (Kind.FILE_STRUCTURE,)),
    # Who, where, which device: a file can name these, but anybody can write them into it.
    (r"(taken|shot|filmed|recorded|made|captured) (by|in|at|on|with|from|during)|my (phone|camera)|who|where|"
     r"photographer|(which|what|whose) (phone|camera|device)|iphone|ipad|canon|nikon|sony|samsung|google pixel|pixel \d+|"
     r"gopro|fujifilm|huawei|xiaomi|oneplus|leica|panasonic|olympus|motorola", (Kind.OUTSIDE_CONTEXT,)),
)
_PATTERNS = tuple((re.compile(rf"\b(?:{words})\b", re.IGNORECASE), kinds) for words, kinds in _WORDS)
_PROGRAM = re.compile(r"\b(?:edit(?:ing|or)? (?:program|software|app)s?|which (?:program|software|app))\b", re.IGNORECASE)
_PART = re.compile(r"[^.;!?\n]+(?:\.\d+[^.;!?\n]*)*")  # a sentence. "29.97" does not end one
_NUMBER = re.compile(r"(?:(at least|at most) )?(\d{1,3}(?:,\d{3})+|\d+) frames\b(?! per)", re.IGNORECASE)
_FORMAT = re.compile(r"\b(jpeg|png|webp|mp4)\b", re.IGNORECASE)
_RATE = re.compile(r"\d+(?:\.\d+)? ?(?:fps|frames per second)|\d+ ?x ?\d+|\d+(?:\.\d+)? (?:seconds|minutes|megapixels)", re.IGNORECASE)
_NO = re.compile(r"\b(not|no|never|without|isn't|wasn't|doesn't|none)\b", re.IGNORECASE)

_QUESTIONS = {
    Kind.METADATA_CONSISTENCY: "Do the dates stored in the file agree with each other?",
    Kind.EDITING_SOFTWARE: "Does the file name an editing program?",
    Kind.FILE_STRUCTURE: "Is the file built in a regular way?",
    Kind.RESAVING: "Is there a sign that the file was changed after it was taken?",
    Kind.LOCAL_DUPLICATION: "Does an area of the picture appear twice?",
    Kind.VIDEO_CONTINUITY: "Does the video show a cut, freeze or repeat?",
    Kind.PROVENANCE_MARK: "Does the file carry the mark of an image generator?",
    Kind.MEASURABLE_PROPERTY: "Does the file have the stated property?",
    Kind.OUTSIDE_CONTEXT: "Is this true? The file alone cannot show it.",
    Kind.OTHER: "What does the file show about this?",
}


@dataclass(frozen=True)
class _Wish:
    """An objective before it has an ID."""

    kind: Kind
    source: FromStatement | FromFact | FromEvidence
    question: str = ""
    check: PropertyCheck | None = None
    quotes: str | None = None
    says: tuple[claims.Claim, ...] = ()


def _property_checks(part: str) -> Iterator[PropertyCheck | None]:
    """Checks that code can run later. None: a property was stated, but nothing measures it."""
    if _NO.search(part):
        return  # "not 900 frames" must not become "900 frames"
    if found := _NUMBER.search(part):
        comparison = {"at least": Comparison.AT_LEAST, "at most": Comparison.AT_MOST}.get(
            (found[1] or "").lower(), Comparison.EQUALS)
        yield PropertyCheck(value_name="frame_count", comparison=comparison, expected=int(found[2].replace(",", "")))
    if found := _FORMAT.search(part):
        yield PropertyCheck(value_name="container", comparison=Comparison.EQUALS, expected=found[1].lower())
    if _RATE.search(part):
        yield None


def _from_words(briefing: Briefing) -> Iterator[_Wish]:
    """Split what the user said into parts that can be checked. Each objective quotes its part."""
    for index, statement in enumerate(briefing.statements):
        broad = False
        for found in _PART.finditer(statement):
            part = found[0].strip()
            if not part:
                continue
            asked = briefing.mode is InputMode.QUESTION or statement[found.end():found.end() + 1] == "?"
            says = () if asked else claims.read(part)
            source = FromStatement(index=index, quote=part)
            checks = list(_property_checks(part))
            # Asking for an editing program is narrower than asking for any edit.
            kinds = dict.fromkeys([Kind.EDITING_SOFTWARE] if _PROGRAM.search(part) else [])
            rest = _PROGRAM.sub(" ", part)
            kinds |= dict.fromkeys(k for pattern, several in _PATTERNS if pattern.search(rest) for k in several)
            fitting = [k for k in kinds if k in briefing.kinds]
            for check in checks:
                yield _Wish(Kind.MEASURABLE_PROPERTY, source, check=check, says=says)
            about_camera = claims.about_a_device(part)
            for kind in fitting:
                yield _Wish(kind, source, says=says,
                            quotes="camera" if about_camera and kind is Kind.OUTSIDE_CONTEXT else None)
            if kinds and not fitting:
                yield _Wish(Kind.OTHER, source, says=says)  # for example "uncut" about a photo
            elif not kinds and not checks:
                if briefing.mode is InputMode.QUESTION and not broad:
                    broad = True  # an open question, such as "Anything odd here?"
                    yield from (_Wish(k, source) for k in _ANY_EDIT if k in briefing.kinds)
                elif len(part.split()) > 2:
                    yield _Wish(Kind.OUTSIDE_CONTEXT, source, says=says)


# ── Objectives from the file ─────────────────────────────────────────

_USUAL_RATES = (23.976, 24, 25, 29.97, 30, 47.952, 48, 50, 59.94, 60, 119.88, 120, 239.76, 240)


def _from_facts(briefing: Briefing) -> Iterator[_Wish]:
    """Nobody claimed anything, so the facts from intake have to suggest what to examine."""
    facts = briefing.facts

    def because(fact: str, kind: Kind, question: str) -> _Wish:
        return _Wish(kind, FromFact(fact=fact), question)

    if facts.get("has_exif") is True:
        yield because("has_exif", Kind.METADATA_CONSISTENCY, "The file has camera metadata. Do its dates agree?")
        yield because("has_exif", Kind.EDITING_SOFTWARE, "The file has camera metadata. Does it name an editing program?")
        yield because("has_exif", Kind.RESAVING, "The file has camera metadata. Does it still fit the picture?")
        yield because("has_exif", Kind.FILE_STRUCTURE, "The file has camera metadata. Was anything added besides it?")
    elif facts.get("has_exif") is False:
        yield because("has_exif", Kind.FILE_STRUCTURE, "The file has no camera metadata. Is it otherwise regular?")
        yield because("has_exif", Kind.PROVENANCE_MARK, "The file has no camera metadata. Does it name a generator instead?")
        yield because("has_exif", Kind.RESAVING, "The file has no camera metadata. Is there another sign of a later change?")
    width, height = facts.get("width", 0), facts.get("height", 0)
    if Kind.LOCAL_DUPLICATION in briefing.kinds and min(width, height) >= 300:
        yield because("width", Kind.LOCAL_DUPLICATION, f"The picture has {width} x {height} pixels, enough to compare areas. "
                      "Does one appear twice?")
    if "frame_count" in facts:
        yield because("frame_count", Kind.FILE_STRUCTURE, f"The video has about {facts['frame_count']} frames. Is it built regularly?")
    if facts.get("duration_s", 0) > 1:
        yield because("duration_s", Kind.VIDEO_CONTINUITY, f"The video lasts {facts['duration_s']} s. Is it continuous?")
    rate = facts.get("frame_rate")
    if rate and not any(abs(rate - usual) < 0.05 for usual in _USUAL_RATES):
        yield because("frame_rate", Kind.EDITING_SOFTWARE, f"{rate} frames per second is unusual. Was the video converted?")


# ── Objectives from evidence ─────────────────────────────────────────

# A sign of one kind makes these worth examining, even if nobody asked about them.
_LEADS_TO = {
    Kind.EDITING_SOFTWARE: (Kind.RESAVING, Kind.LOCAL_DUPLICATION),
    Kind.RESAVING: (Kind.EDITING_SOFTWARE, Kind.LOCAL_DUPLICATION),
    Kind.METADATA_CONSISTENCY: (Kind.EDITING_SOFTWARE, Kind.RESAVING),
    Kind.FILE_STRUCTURE: (Kind.EDITING_SOFTWARE,),
    Kind.LOCAL_DUPLICATION: (Kind.RESAVING, Kind.EDITING_SOFTWARE),
    Kind.PROVENANCE_MARK: (Kind.METADATA_CONSISTENCY,),
}


@dataclass(frozen=True)
class _Shown:
    """One record and what it shows about one objective."""

    evidence: EvidenceSeen
    reading: Reading
    strength: EvidenceStrength

    @property
    def against(self) -> bool:
        return self.reading.relation is Relation.CONTRADICTS


def _shown(objective: Objective, briefing: Briefing) -> list[_Shown]:
    found = []
    for item in briefing.evidence:
        rule = POLICY.rule(item.tool_id, item.version)
        if objective.quotes == "camera":  # looked up and quoted. It can never settle the question
            strength, state = item.strength, camera(item.values)
            reading = Reading(Relation.UNCERTAIN, STATEMENTS[state], state is not Lookup.INSUFFICIENT) if state else None
        elif objective.kind is Kind.MEASURABLE_PROPERTY:
            reading = compare(objective.check, item.values, rule) if objective.check else None
            decided = reading and reading.relation is not Relation.UNCERTAIN
            strength = EvidenceStrength.MEASURED if decided else item.strength
        else:
            reader, strength = rule.readings.get(objective.kind), item.strength
            reading = reader(item.values) if reader else None
        if reading:
            found.append(_Shown(item, reading, strength))
    return found


def _status(objective: Objective, shown: list[_Shown]) -> ClaimStatus:
    """The same rules as the validator's, which checks it again and has the last word."""
    items = [Item(WeighedEvidence(
        evidence_id=s.evidence.evidence_id, relation=s.reading.relation, strength=s.strength, counted=True,
        statement=s.reading.statement), group=s.evidence.independence_group,
        detector=POLICY.rule(s.evidence.tool_id, s.evidence.version).neural_detector) for s in shown]
    allowed = allowed_statuses(objective.kind, items)
    return next((s for s in (ClaimStatus.CONTRADICTED, ClaimStatus.SUPPORTED) if s in allowed), ClaimStatus.UNRESOLVED)


# ── Steps ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Step:
    tool_id: str
    arguments: tuple[tuple[str, object], ...]
    objective_ids: tuple[str, ...]
    purpose: str
    known: bool  # whether the briefing holds the arguments of this tool


def _can_answer(tool: ToolLine, objective: Objective) -> bool:
    rule = POLICY.rule(tool.tool_id, tool.version)
    if objective.quotes:
        return tool.category == "metadata"
    if objective.kind is Kind.MEASURABLE_PROPERTY:
        return objective.check is not None and objective.check.value_name in rule.measured
    return objective.kind in rule.readings


def _arguments(tool: ToolLine) -> dict[str, object] | None:
    """Required arguments, as wide as possible. None: the rules cannot choose them."""
    chosen: dict[str, object] = {}
    for name, wanted in (tool.arguments or {}).items():
        if wanted["required"]:
            if wanted["type"] != "choice":
                return None
            chosen[name] = "all" if "all" in wanted["options"] else wanted["options"][0]
    return chosen


def _tries(briefing: Briefing, tool_id: str, arguments: dict) -> tuple[int, bool]:
    """How often this step was asked for, and whether it may be asked for once more."""
    earlier = [a for a in briefing.actions if a.tool_id == tool_id and a.arguments == arguments]
    again = len(earlier) == 1 and earlier[0].status is not ActionStatus.SUCCEEDED and earlier[0].error.retryable
    return len(earlier), not earlier or again


def _steps(briefing: Briefing, objectives: tuple[Objective, ...]) -> list[_Step]:
    """Everything still worth doing, most useful first. The order depends on the case."""
    shown = {o.objective_id: _shown(o, briefing) for o in objectives}
    settled = {o.objective_id for o in objectives if _status(o, shown[o.objective_id]) is ClaimStatus.CONTRADICTED}
    doubtful = {k for k, s in shown.items() if k not in settled and any(x.against for x in s)}
    signs = {o.kind for o in objectives if any(x.against for x in shown[o.objective_id])}
    led_to = {k for sign in signs for k in _LEADS_TO.get(sign, ())} - signs
    steps = []
    for tool in briefing.tools:
        serves = [o for o in objectives if o.objective_id not in settled and _can_answer(tool, o)]
        arguments = _arguments(tool)
        if not serves or arguments is None or not _tries(briefing, tool.tool_id, arguments)[1]:
            continue
        # A second, independent opinion on a sign comes first, then what the sign leads to, then the widest tool.
        again = sum(o.objective_id in doubtful for o in serves)
        follow = sum(o.kind in led_to for o in serves)
        about = ", ".join(dict.fromkeys(o.kind.replace("_", " ") for o in serves))
        purpose = f"{'Second opinion on' if again else 'Follow up the sign' if follow else 'Examine'}: {about}"
        steps.append((-again, -follow, -len(serves), tool.tool_id, _Step(
            tool.tool_id, tuple(arguments.items()), tuple(o.objective_id for o in serves), purpose[:400],
            tool.arguments is not None)))
    ordered = [s[-1] for s in sorted(steps, key=lambda s: s[:4])]
    return ordered or list(_closer_looks(briefing, objectives, shown, settled))


_QUARTERS = ((0.0, 0.0), (0.45, 0.0), (0.0, 0.45), (0.45, 0.45))


def _closer_looks(briefing: Briefing, objectives, shown: dict, settled: set[str]) -> Iterator[_Step]:
    """If a whole picture had to be shrunk and showed nothing, look at its quarters in full size."""
    for objective in objectives:
        found = shown[objective.objective_id]
        if objective.objective_id in settled or any(s.against for s in found):
            continue
        for item in (s.evidence for s in found if s.evidence.values.get("scale_searched", 1) < 0.999):
            tool = next((t for t in briefing.tools if t.tool_id == item.tool_id), None)
            action = next(a for a in briefing.actions if a.action_id == item.action_id)
            if tool is None or action.arguments or not {"x", "y", "width", "height"} <= set(tool.arguments or {}):
                continue
            for x, y in _QUARTERS:
                arguments = {"x": x, "y": y, "width": 0.55, "height": 0.55}
                if _tries(briefing, tool.tool_id, arguments)[1]:
                    yield _Step(tool.tool_id, tuple(arguments.items()), (objective.objective_id,),
                                f"Closer look at the quarter from {x:.0%} / {y:.0%}: the whole picture was searched shrunk", True)


# ── The investigator ─────────────────────────────────────────────────


class RulesInvestigator:
    actor = Actor(kind="rules", name="rules-investigator", version="1.1.0")

    def decide(self, briefing: Briefing) -> str:
        return _decide(briefing).model_dump_json()


def _new_objectives(briefing: Briefing) -> tuple[Objective, ...]:
    """At the start from the user or the file, later from what the evidence shows."""
    wishes: list[_Wish] = []
    if not briefing.objectives:
        wishes = list(_from_facts(briefing) if briefing.mode is InputMode.MEDIA_ONLY else _from_words(briefing))
        if not wishes:  # for example a tiny picture, or a statement of two words
            source = FromStatement(index=0, quote=briefing.statements[0]) if briefing.statements else FromFact(
                fact=next(iter(briefing.facts)))
            wishes = [_Wish(Kind.FILE_STRUCTURE, source)]
    else:
        asked = {o.kind for o in briefing.objectives}
        for objective in briefing.objectives:
            sign = next((s for s in _shown(objective, briefing) if s.against), None)
            for kind in _LEADS_TO.get(objective.kind, ()) if sign else ():
                if kind in briefing.kinds and kind not in asked:
                    asked.add(kind)
                    wishes.append(_Wish(kind, FromEvidence(evidence_id=sign.evidence.evidence_id),
                                        f"{sign.evidence.evidence_id} shows a sign of a change. {_QUESTIONS[kind]}"))
    first, seen, parts, result = int(briefing.next_objective[4:]), set(), {}, []
    for wish in wishes[:20 - len(briefing.objectives)]:
        if (wish.kind, wish.source, wish.check) in seen:
            continue
        seen.add((wish.kind, wish.source, wish.check))
        name = f"obj-{first + len(result)}"
        result.append(Objective(
            objective_id=name, kind=wish.kind, source=wish.source, check=wish.check, quotes=wish.quotes,
            question=wish.question or _QUESTIONS[wish.kind]))
        parts.setdefault(wish.source, (wish.says, []))[1].append(len(result) - 1)
    return _linked(result, list(parts.values()))


# Which objective of a claim stands for it, if the claim has several.
_STANDS_FOR = {"edited": Kind.EDITING_SOFTWARE, "generated": Kind.PROVENANCE_MARK, "one_take": Kind.VIDEO_CONTINUITY,
               "date": Kind.METADATA_CONSISTENCY, "device": Kind.OUTSIDE_CONTEXT}


def _linked(objectives: list[Objective], parts: list[tuple[tuple[claims.Claim, ...], list[int]]]) -> tuple[Objective, ...]:
    """Link claims that cannot both be true, before any tool runs. Both stay, in the user's words."""
    def stands_for(places: list[int], topic: str) -> int:
        kind = _STANDS_FOR.get(topic, Kind.MEASURABLE_PROPERTY)
        return next((p for p in places if objectives[p].kind is kind), places[0])

    links: dict[int, dict[str, object]] = {}
    for number, (says, places) in enumerate(parts):
        for earlier, others in parts[:number]:
            if found := claims.conflict(earlier, says):
                topic, reason = found
                target = objectives[stands_for(others, topic)].objective_id
                links.setdefault(stands_for(places, topic), {}).setdefault(target, reason)
    return tuple(
        o.model_copy(update={"conflicts_with": tuple(links[n]), "conflict_reasons": tuple(links[n].values())})
        if n in links else o for n, o in enumerate(objectives))


def _decide(briefing: Briefing) -> Decision:
    new = _new_objectives(briefing)
    objectives = (*briefing.objectives, *new)
    shown = {o.objective_id: _shown(o, briefing) for o in objectives}
    assessments = _assessments(briefing, shown)
    steps = _steps(briefing, objectives)
    last_reply = briefing.left.planner_calls <= 1
    done = not steps or last_reply or not briefing.left.tool_calls
    findings = _findings(briefing, objectives, shown, steps, done)
    if done:
        return Decision(objectives=new, assessments=assessments, findings=findings,
                        next=_finish(briefing, objectives, shown, steps))

    plan, place = _plan(briefing, steps, bool(new))
    step, steps_of_plan = steps[0], (plan or briefing.plan).steps
    if not step.known:
        action = OpenTools(name=step.tool_id, reason=f"Its arguments are needed for: {step.purpose}"[:400])
    else:
        tried, _ = _tries(briefing, step.tool_id, dict(step.arguments))
        action = UseTool(step_id=steps_of_plan[place].step_id, tool_id=step.tool_id, arguments=dict(step.arguments),
                         objective_ids=step.objective_ids,
                         reason=("The first try failed for a temporary reason. " if tried else "") + step.purpose[:300])
    return Decision(objectives=new, assessments=assessments, plan=plan, findings=findings, next=action)


def _assessments(briefing: Briefing, shown: dict[str, list[_Shown]]) -> tuple[EvidenceLink, ...]:
    known = {(a.evidence_id, a.objective_id) for a in briefing.assessments}
    return tuple(
        EvidenceLink(evidence_id=s.evidence.evidence_id, objective_id=objective_id, relation=s.reading.relation,
                     note=s.reading.statement[:400])
        for objective_id, several in shown.items() for s in several
        if (s.evidence.evidence_id, objective_id) not in known)[:200]


def _findings(
    briefing: Briefing, objectives, shown: dict[str, list[_Shown]], steps: list[_Step], done: bool,
) -> tuple[NewFinding, ...]:
    """Each objective gets its finding as soon as no step can add to it, so that a limit loses nothing."""
    waiting = {i for s in steps for i in s.objective_ids}
    earlier = {f.objective_id: (f.status, f.evidence_ids) for f in briefing.findings}
    findings = []
    for objective in objectives:
        several = shown[objective.objective_id]
        status = _status(objective, several)
        if objective.objective_id in waiting and not done and status is not ClaimStatus.CONTRADICTED:
            continue
        cited = tuple(s.evidence.evidence_id for s in several)
        if earlier.get(objective.objective_id) != (status, cited):
            findings.append(NewFinding(objective_id=objective.objective_id, status=status, evidence_ids=cited,
                                       explanation=_explain(objective, status, several)))
    return tuple(findings)


def _explain(objective: Objective, status: ClaimStatus, shown: list[_Shown]) -> str:
    names = {r: [s.evidence.evidence_id for s in shown if s.reading.relation is r] for r in Relation}
    against, support = ", ".join(names[Relation.CONTRADICTS]), ", ".join(names[Relation.SUPPORTS])
    if status is ClaimStatus.CONTRADICTED:
        text = f"Contradicted by {against}."
    elif status is ClaimStatus.SUPPORTED:
        text = f"{support} fits, and nothing speaks against it."
        text += " This shows consistency only." if objective.kind in CONSISTENCY_ONLY else ""
    elif against and support:
        text = f"{support} and {against} conflict."
    elif against:
        text = f"{against} is a weak sign against it, and not enough alone."
    elif objective.kind is Kind.OUTSIDE_CONTEXT:
        text = "The file cannot show this."
    else:
        text = "The evidence does not settle it." if shown else "No usable tool can examine this."
    return text[:400]


def _plan(briefing: Briefing, steps: list[_Step], new_objectives: bool) -> tuple[NewPlan | None, int]:
    """Keep the plan if its last steps are exactly what is left to do. Otherwise revise it.

    Also returns the place of the next step.
    """
    wanted = tuple((s.tool_id, s.objective_ids[0], s.purpose) for s in steps[:20])
    if briefing.plan:
        current = tuple((s.tool_id, s.objective_id, s.purpose) for s in briefing.plan.steps)
        if current[-len(wanted):] == wanted:
            return None, len(current) - len(wanted)
    last = briefing.actions[-1] if briefing.actions else None
    if last is None:
        why = "Start with the tool that can say something about the most open objectives."
    elif last.status is not ActionStatus.SUCCEEDED:
        why = f"{last.action_id} gave no result ({last.error.code}), so the rest is planned without it."
    elif new_objectives:
        why = f"{last.action_id} found a sign that raises a new question."
    elif any(s.purpose.startswith("Second opinion") for s in steps):
        why = f"{last.action_id} found a sign, and an independent check of it comes first now."
    elif any(s.purpose.startswith("Follow up") for s in steps):
        why = f"{last.action_id} found a sign, and what it leads to comes first now."
    elif any(s.purpose.startswith("Closer look") for s in steps):
        why = f"{last.action_id} could not see small details, so parts are examined closely."
    else:
        why = f"{last.action_id} settled a part, so the remaining steps changed."
    revised = last is not None and briefing.plan is not None
    return NewPlan(
        steps=tuple(PlanStep(step_id=f"step-{n}", tool_id=tool, objective_id=objective, purpose=purpose)
                    for n, (tool, objective, purpose) in enumerate(wanted, start=1)),
        reason=why, triggered_by=last.action_id if revised else None), 0


def _finish(briefing: Briefing, objectives, shown: dict[str, list[_Shown]], steps: list[_Step]) -> Finish:
    """Enough evidence means that every objective was concluded. Otherwise say what is missing for the rest."""
    if steps:
        return Finish(reason="limit_reached", explanation=f"{len(steps)} useful steps were left when a limit was reached.")
    left = [o for o in objectives if _status(o, shown[o.objective_id]) is ClaimStatus.UNRESOLVED]
    if not left and not briefing.problem:
        return Finish(reason="enough_evidence", explanation="Every objective was concluded from evidence.")
    tried = {i for a in briefing.actions if a.status is not ActionStatus.SUCCEEDED for i in a.objective_ids}
    why: dict[str, list[str]] = {}
    for objective in left:
        found = shown[objective.objective_id]
        if objective.kind in (Kind.OUTSIDE_CONTEXT, Kind.OTHER):
            reason = "The file cannot show"
        elif any(s.reading.completed for s in found):
            reason = "Examined without a conclusion"
        elif found:
            reason = "The checks could not be completed for"
        elif objective.objective_id in tried:
            reason = "A needed tool gave no result for"
        else:
            reason = "No usable tool can examine"
        why.setdefault(reason, []).append(objective.objective_id)
    text = " ".join(f"{reason}: {', '.join(names)}." for reason, names in why.items())
    return Finish(reason="no_useful_step", explanation=(text or "No further step would help.")[:400])
