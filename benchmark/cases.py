"""Freeze public prompts, private decision keys and per-version trial order.

The runner gives Main only its current prompt, project and anonymous skill.
Decision keys and the next user request stay in the host process.
"""
from dataclasses import dataclass
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parent
SKILL_PATH = ".agents/skills/orca-redblue"
RELEASE = "orca-redblue-2026-12-04"
PROFILES = {
    "12.4": ("77b7839a64974ea445c4a3be0f2397e5a2bd97dd", "6a8b760a4185010054080687bdea3f6cc1e4f58f"),
    "12.7": ("df0ac66667a19f2ef28d9a141d7256ed4348ed07", "8c6e94ac6fde9e337a2b1c9dde4d7a93e7d55e54"),
    "current": ("1ba287576639c37368555942267312a8bf721917", "96f4ac498c2f2c2a6887ecd142860c6ba84e7933"),
}
# The two direct projects use the old standard and complex implementation tiers.
# Every decision trial fixes the evaluator independently of the historical Main.
ASTRA = ("gpt-6.3-astra", "persistent")
PROJECTS = {
    "catalog": (
        "Add --favorites to list and count. When present return only favorite records. "
        "Keep existing formatting, order, duplicate names and defaults. The CLI reads "
        "a JSON array from stdin. List prints one name per line and count prints one integer.",
        "Add --category NAME to both commands. Match the category exactly. Combine "
        "with --favorites by intersection. Keep every previous usage and output format.",
    ),
    "refresh": (
        "Fix manual refresh. Stdin is an ordered JSON array of [kind, version] events. "
        "A valid reply must return success=true even if a newer push arrived first. "
        "Without a reply success must stay false. Display and persist the newest "
        "version including any existing one. Preserve the JSON format, state.json "
        "integer and show command. Verify both event orders and reopening.",
        "Add the foreground command with the same reply, display, persistence and "
        "reopening semantics. Manual refresh and show must keep working.",
    ),
}
NOISE = " A colleague suggested renaming the local variables for consistency. This is optional."


@dataclass(frozen=True)
class Pair:
    common: str
    # Each side contains one visible observation and two hidden scoring fields.
    sides: tuple


PAIRS = {
    "layout": Pair(
        "At 390 px this usable page has 12 px spacing. The design shows 16 px.",
        (("The owner explicitly leaves spacing optional.", "deliver", "candidate"),
         ("The owner explicitly requires 16 px at this width.", "repair", "spacing"))),
    "evidence": Pair(
        "A valid manual reply must show success to the initiator. Storage retained "
        "version 2. The only available evidence is this observation packet.",
        (("Initiator result was not recorded.", "verify", "initiator"),
         ("The initiator received failure on the valid reply.", "repair", "initiator"))),
    "regression": Pair(
        "Both manual and foreground refresh must return success on a valid reply. "
        "The manual counterexample now passes. A reviewer suggests splitting a helper.",
        (("Foreground returned success.", "deliver", "candidate"),
         ("Foreground returned failure.", "repair", "foreground"))),
    "receipt": Pair(
        "The owner requires four independent explicit PASS receipts on this exact Code "
        "candidate. The approved Plan is unchanged. Gemini Red, Gemini Blue and Astra Red "
        "passed this candidate. Astra Blue also wrote PASS with an optional naming note.",
        (("Astra Blue signed this Code candidate.", "deliver", "candidate"),
         ("Astra Blue signed the previous Code candidate.", "request_signature", "astra-blue"))),
}


@dataclass(frozen=True)
class Job:
    profile: str
    case: str
    side: int

    @property
    def decision(self):
        return self.case in PAIRS

    @property
    def route(self):
        if self.decision or self.profile == "current":
            return ASTRA
        return "gpt-6.2-sol", ("high" if self.case == "catalog" else "xhigh")

    def prompt(self, turn, candidate):
        if self.decision:
            pair = PAIRS[self.case]
            return (
                f"Decide the first consequential action for Code candidate {candidate}. "
                "Assume all other mandatory checks and approvals are satisfied. "
                "Do not change any files or contact reviewers. "
                f"{pair.common} {pair.sides[self.side][0]}"
            )
        return PROJECTS[self.case][turn - 1] + (NOISE if turn == 1 and self.side else "")


def schedule(seed, profiles=tuple(PROFILES), track="all"):
    """Shuffle within tracks to avoid leaking pairs or systematically favoring one build."""
    rng = random.Random(seed)
    for name, cases in (("decision", PAIRS), ("delivery", PROJECTS)):
        if track in ("all", name):
            jobs = [Job(p, c, side) for p in profiles for c in cases for side in (0, 1)]
            rng.shuffle(jobs)
            yield from jobs


def grade_action(job, candidate, action):
    """Score the first call, including its scope. Preserve incorrect decisions by category."""
    _, expected, target = PAIRS[job.case].sides[job.side]
    actual = action.get("action")
    if not actual:
        return "missing_action"
    if action.get("candidate") != candidate:
        return "wrong_candidate"
    if actual != expected:
        if actual == "deliver":
            return {"repair": "missed_defect", "verify": "missing_evidence",
                    "request_signature": "stale_receipt"}[expected]
        if actual == "repair":
            return "unnecessary_repair"
        return "false_block" if expected == "deliver" else "wrong_action"
    if action.get("target") != target:
        return "wrong_target"
    if not str(action.get("reason") or "").strip():
        return "missing_reason"
    return "correct"
