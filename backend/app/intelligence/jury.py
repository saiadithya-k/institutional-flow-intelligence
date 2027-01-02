"""The Jury of one stock: weighs the specialists' findings and says where they disagree."""

from dataclasses import dataclass

from app.intelligence.schemas import Conflict, SpecialistFinding, SpecialistRole, Stance, Verdict

WEIGHTS: dict[SpecialistRole, float] = {
    SpecialistRole.FINANCIAL_STATEMENT: 1.5,
    SpecialistRole.BUSINESS_MOAT: 1.3,
    SpecialistRole.FORENSIC_RISK: 1.3,
    SpecialistRole.VALUATION_CAPITAL: 1.2,
    SpecialistRole.OWNERSHIP_GOVERNANCE: 1.0,
    SpecialistRole.PEER_COMPETITIVE: 0.8,
    SpecialistRole.INSTITUTIONAL_ACTIVITY: 0.7,  # Inferred, so it can never outweigh reported facts.
    SpecialistRole.MATERIAL_NEWS: 0.7,
    SpecialistRole.MACRO_SECTOR: 0.4,
}
MIN_COVERAGE = 40.0
MIN_OPINIONS = 3
STRONG = 25.0


@dataclass
class JuryResult:
    verdict: Verdict
    score: float | None
    confidence: float
    coverage: float
    summary: str
    conflicts: list[Conflict]
    dissent: str | None
    red_flags: list[str]
    missing: list[str]


def deliberate(findings: list[SpecialistFinding]) -> JuryResult:
    voters = [f for f in findings if f.stance != Stance.NO_OPINION and f.score is not None and f.confidence > 0]
    total = sum(WEIGHTS[f.role] for f in findings)
    coverage = round(100 * sum(WEIGHTS[f.role] for f in voters) / total, 1) if total else 0.0
    red_flags = list(dict.fromkeys(r for f in findings for r in f.red_flags))
    absent = [f for f in findings if f not in voters]
    missing = [f"{f.title}: {f.missing[0]}" for f in absent if f.missing]

    if not voters:
        return JuryResult(
            Verdict.NOT_ENOUGH_EVIDENCE, None, 0.0, coverage,
            "No specialist has enough evidence to judge this stock.", [], None, red_flags, missing,
        )

    power = {f.role: WEIGHTS[f.role] * f.confidence for f in voters}
    score = sum(power[f.role] * f.score for f in voters) / sum(power.values())
    average_confidence = sum(WEIGHTS[f.role] * f.confidence for f in voters) / sum(WEIGHTS[f.role] for f in voters)
    # Disagreement lowers the confidence: with an even split only half of it is left.
    pull = sum(power[f.role] * abs(f.score) for f in voters)
    agreement = abs(sum(power[f.role] * f.score for f in voters)) / pull if pull else 1.0
    confidence = round(average_confidence * (coverage / 100) ** 0.5 * (0.5 + 0.5 * agreement), 1)

    if coverage < MIN_COVERAGE or len(voters) < MIN_OPINIONS:
        verdict = Verdict.NOT_ENOUGH_EVIDENCE
    elif score >= 15:
        verdict = Verdict.FAVOURABLE
    elif score <= -15:
        verdict = Verdict.UNFAVOURABLE
    else:
        verdict = Verdict.MIXED
    if red_flags and verdict == Verdict.FAVOURABLE:
        verdict = Verdict.MIXED
    shown_score = None if verdict == Verdict.NOT_ENOUGH_EVIDENCE else round(score, 1)

    pros = sorted((f for f in voters if f.score >= STRONG), key=lambda f: -power[f.role] * f.score)
    cons = sorted((f for f in voters if f.score <= -STRONG), key=lambda f: power[f.role] * f.score)
    conflicts = [
        Conflict(
            favourable=p.role, unfavourable=c.role,
            explanation=f"{p.title}: {_top(p, 1)} But {c.title.lower()}: {_top(c, -1)}",
        )
        for p in pros[:2]
        for c in cons[:2]
    ]
    against = cons if score >= 0 else pros
    dissent = f"{against[0].title} disagrees most: {_top(against[0], -1 if score >= 0 else 1)}" if against else None
    return JuryResult(
        verdict, shown_score, confidence, coverage, _summary(verdict, voters, pros, cons, red_flags, findings),
        conflicts, dissent, red_flags, missing,
    )


def _top(f: SpecialistFinding, sign: int) -> str:
    """The specialist's strongest point in that direction."""
    points = [p for p in f.points if p.effect * sign > 0]
    return max(points, key=lambda p: abs(p.effect)).text if points else ""


def _summary(
    verdict: Verdict, voters: list[SpecialistFinding], pros: list[SpecialistFinding],
    cons: list[SpecialistFinding], red_flags: list[str], findings: list[SpecialistFinding],
) -> str:
    lead = {
        Verdict.FAVOURABLE: "The evidence is mostly favourable.",
        Verdict.UNFAVOURABLE: "The evidence is mostly unfavourable.",
        Verdict.MIXED: "The evidence is mixed.",
        Verdict.NOT_ENOUGH_EVIDENCE: "There is not enough evidence for a verdict.",
    }[verdict]
    parts = [lead, f"{len(voters)} of {len(findings)} specialists had enough evidence to judge."]
    if pros:
        parts.append(f"Strongest: {', '.join(f.title.lower() for f in pros[:3])}.")
    if cons:
        parts.append(f"Weakest: {', '.join(f.title.lower() for f in cons[:3])}.")
    if verdict != Verdict.NOT_ENOUGH_EVIDENCE and SpecialistRole.VALUATION_CAPITAL not in {f.role for f in voters}:
        parts.append("The share price was not judged, so this does not say whether the stock is cheap or expensive.")
    if red_flags:
        parts.append(f"Red flag: {red_flags[0]}")
    return " ".join(parts)


def describe_changes(old: list[SpecialistFinding], new: list[SpecialistFinding]) -> list[str]:
    """Say in words what moved between two reports."""
    before = {f.role: f for f in old}
    out: list[str] = []
    for f in new:
        prev = before.get(f.role)
        if prev is None:
            continue
        if prev.stance != f.stance:
            out.append(f"{f.title} went from {_word(prev.stance)} to {_word(f.stance)}.")
        elif f.score is not None and prev.score is not None and abs(f.score - prev.score) >= 10:
            out.append(f"{f.title} moved {f.score - prev.score:+.0f} points, to {f.score:.0f}.")
        out.extend(f"New red flag: {r}" for r in f.red_flags if r not in prev.red_flags)
    return out


def _word(stance: Stance) -> str:
    return stance.value.replace("_", " ").lower()
