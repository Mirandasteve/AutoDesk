"""
AutoDesk - Priority Engine
==========================

Deterministic, explainable priority assignment for IT tickets.

IMPORTANT (see SRS section 12)
-------------------------------
Priority is NOT produced by the DistilBERT category classifier. DistilBERT
predicts the *category* only. Priority is decided by this independent,
rule-based (keyword + score) engine so that the decision can be justified in a
viva and audited per ticket.

The whole rule set is declared once, at the top of this file, in
``DEFAULT_KEYWORD_TIERS`` / ``DEFAULT_THRESHOLDS`` / ``DEFAULT_MODIFIERS``.
Nothing is duplicated in other modules, and every tier can be overridden from
the environment (``PRIORITY_RULES_FILE``) without touching business logic.

Scoring model
-------------
    raw_score = SUM(weight of every keyword tier matched)
              + SUM(delta of every context modifier matched)

    severity_band = assessed from scope, business impact, service availability,
                    urgency and the presence/absence of a workaround

    High/Critical require independent evidence, not one context-bearing phrase.
    Questions and hypothetical examples are treated as non-incidents.

    final_score = raw_score clamped into the range of ``severity_band``;
                  with no assessed band it is capped below the High threshold

    Custom rule files keep the legacy free-scoring behaviour unless they set
    ``enforce_severity_context: true``.

    final_score >= 100  ->  Critical
    final_score >=  60  ->  High
    final_score >=  25  ->  Medium
    otherwise           ->  Low

The clamp is the important correction. Generic words such as "issue" or
"cannot" can no longer push a cosmetic request into Medium, and an
organization-wide outage can no longer be reported as Medium just because none
of the old exact phrases matched. A single urgent-sounding word still cannot
produce High or Critical: that requires evidence of broad impact or lost service.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Priorities supported by the system (must match database CHECK constraint)
# ---------------------------------------------------------------------------
PRIORITIES: Tuple[str, ...] = ("Low", "Medium", "High", "Critical")
PRIORITY_SET = frozenset(PRIORITIES)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
#: Keyword tiers. Each tier owns a numeric weight and a list of phrases.
#: Phrases are matched case-insensitively on word boundaries.
DEFAULT_KEYWORD_TIERS: Dict[str, Dict[str, Any]] = {
    # ---------------- Critical: full business stoppage -------------------
    "critical": {
        "weight": 100,
        "description": "Complete outage / total loss of a core IT service",
        "phrases": [
            "server down",
            "servers are down",
            "server is down",
            "entire system down",
            "whole system down",
            "entire network down",
            "production down",
            "production server down",
            "complete outage",
            "total outage",
            "full outage",
            "critical failure",
            "everything is down",
            "all services down",
            "company wide outage",
            "all servers offline",
            "data centre down",
            "datacenter down",
            "disaster recovery",
            "ransomware attack",
            "major security breach",
            "security breach",
            "data loss",
            "lost all my data",
            "cannot access anything",
            "nobody can login",
            "no one can login",
            "everyone is locked out",
        ],
    },
    # ---------------- High: severe impact on work -------------------
    "high": {
        "weight": 60,
        "description": "Severe impact, an urgent blocker for the requester",
        "phrases": [
            "urgent",
            "urgently",
            "asap",
            "immediately",
            "cannot work",
            "can not work",
            "can't work",
            "unable to work",
            "blocked",
            "business blocked",
            "blocking my work",
            "block my work",
            "stopped me from working",
            "major issue",
            "major problem",
            "severe issue",
            "severe problem",
            "department unavailable",
            "team unavailable",
            "not able to work",
            "work has stopped",
            "work stopped",
            "cannot complete my work",
            "cannot attend",
            "missing important meeting",
            "deadline",
            "cannot submit",
            "unable to submit",
            "payment failed",
            "cannot reach the office network",
        ],
    },
    # ---------------- Medium: a real but non-blocking fault -------------------
    "medium": {
        "weight": 30,
        "description": "Annoying fault that degrades normal working",
        "phrases": [
            "not working",
            "stopped working",
            "isn't working",
            "is not working",
            "not responding",
            "not responding",
            "does not work",
            "doesn't work",
            "will not open",
            "cannot open",
            "can't open",
            "unable to open",
            "error",
            "errors",
            "error message",
            "crash",
            "crashes",
            "crashing",
            "freezes",
            "freezing",
            "very slow",
            "too slow",
            "unable",
            "cannot",
            "can't",
            "issue",
            "problem",
            "trouble",
            "fails",
            "failed",
            "broken",
        ],
    },
    # ---------------- Low: request / question / routine install -------------------
    "low": {
        "weight": 8,
        "description": "Information request, routine request or minor nuisance",
        "phrases": [
            "request",
            "requests",
            "requesting",
            "install",
            "installation",
            "installing",
            "setup",
            "set up",
            "configure",
            "configuration",
            "information",
            "info",
            "details",
            "how do i",
            "how to",
            "where can i",
            "question",
            "query",
            "minor",
            "small issue",
            "assistance",
            "help",
            "guidance",
            "advice",
            "suggestion",
            "recommendation",
            "when will",
            "documentation",
            "guide",
            "manual",
        ],
    },
}

#: Score -> priority cut-offs, evaluated from the highest threshold downwards.
DEFAULT_THRESHOLDS: Dict[str, int] = {
    "Critical": 100,
    "High": 60,
    "Medium": 25,
}

#: Additional additive deltas applied on top of the keyword score.
#: Positive values escalate, negative values de-escalate.
DEFAULT_MODIFIERS: Dict[str, Dict[str, Any]] = {
    # ---- escalation modifiers ----
    "many_affected": {
        "delta": 25,
        "description": "Reported as affecting several people, not just the requester",
        "phrases": [
            "many users",
            "several people",
            "a few of us",
            "my colleagues",
            "my teammates",
            "other employees",
            "half the office",
            "several of us",
            "everyone in my",
            "whole team",
            "entire team",
            "the whole floor",
            "multiple users",
        ],
    },
    "hard_deadline": {
        "delta": 20,
        "description": "Explicit time pressure attached to the request",
        "phrases": [
            "before end of day",
            "end of day",
            "eod",
            "by tonight",
            "this afternoon",
            "within the hour",
            "in the next hour",
            "client meeting",
            "customer meeting",
            "presentation today",
            "exam",
            "payroll",
            "payroll deadline",
        ],
    },
    "security_sensitive": {
        "delta": 25,
        "description": "Possible security / compliance exposure",
        "phrases": [
            "suspicious email",
            "phishing",
            "stolen laptop",
            "lost laptop",
            "left my laptop",
            "account hacked",
            "someone accessed my account",
            "unauthorised access",
            "unauthorized access",
            "wrong password reset",
            "password reset by someone",
            "confidential file",
        ],
    },
    # ---- de-escalation modifiers ----
    "informational": {
        "delta": -25,
        "description": "Purely a question / how-to request with no fault",
        "phrases": [
            "just a question",
            "just wondering",
            "curious",
            "out of curiosity",
            "no urgency",
            "whenever you get a chance",
            "not urgent",
            "no rush",
            "whenever free",
            "for my records",
            "wanted to know",
            "please advise",
        ],
    },
    "workaround_present": {
        "delta": -10,
        "description": "Requester already has a usable workaround",
        "phrases": [
            "i can still work",
            "i can work around it",
            "i have a workaround",
            "it is inconvenient but",
            "not stopping my work",
            "i managed to finish",
            "it works sometimes",
        ],
    },
}

#: Keywords that suppress the default Medium floor for pure information
#: requests, e.g. "how do i install x" contains the Medium word "unable"
#: far less often, but "cannot" in "cannot find the install guide" should be Low.
DEFAULT_NEGATIVE_PATTERN = re.compile(
    r"\b(?:how (?:do|can|would) i|where (?:do|can) i|is it possible to know)\b"
)


# ---------------------------------------------------------------------------
# Severity assessment signals
# ---------------------------------------------------------------------------
#: Independent of the keyword tiers above, these signals describe *impact*
#: rather than vocabulary. They are matched with the same word-boundary helper
#: so punctuation, casing and hyphenation cannot change the verdict.
#:
#: The keyword tiers supply evidence; the severity signals decide which score
#: band that evidence is allowed to land in. This keeps the audit trail while
#: fixing the old failure mode where "issue" alone meant Medium and a
#: company-wide outage with unfamiliar wording stayed at Medium.
DEFAULT_SEVERITY_SIGNALS: Dict[str, Dict[str, Any]] = {
    "non_incident": {
        "description": "A question, definition or example rather than a reported incident",
        "phrases": [
            "hypothetical", "hypothetically", "for example", "just an example",
            "example only", "not an incident", "no incident", "definition",
            "define", "what is", "what does", "what do", "mean", "means",
            "can you explain", "could you explain", "please explain",
            "explain what", "general question", "policy question",
            "procedure question", "documentation question", "in general",
            "just wondering", "out of curiosity", "question",
        ],
    },
    "total_outage": {
        "description": "A complete or organisation-wide loss of service",
        "phrases": [
            "complete outage", "total outage", "full outage", "major outage",
            "company wide outage", "organization wide outage",
            "organisation wide outage", "entire network down",
            "whole network down", "entire network is down",
            "whole network is down", "entire system down",
            "entire system is down", "whole system down",
            "whole system is down", "all services down", "all systems down",
            "everything is down",
            "all servers offline", "entire building offline",
            "business operations have stopped", "critical operations have stopped",
        ],
    },
    "org_wide_impact": {
        "description": "Impact spans the whole organisation, not one team or department",
        "phrases": [
            "entire organization", "whole organization", "entire organisation",
            "whole organisation", "entire company", "whole company",
            "company wide", "organization wide", "organisation wide",
            "all departments", "across all departments", "every department",
            "all employees", "everyone in the company", "the whole office",
            "entire office", "whole office", "entire building", "whole building",
            "all users", "all staff", "entire system", "whole system",
            "all services", "all systems", "everything", "nobody can", "no one can",
        ],
    },
    "complete_outage": {
        "description": "A core service is unavailable, not merely slow or faulty",
        "phrases": [
            "complete outage", "total outage", "full outage", "major outage",
            "company wide outage", "organization wide outage", "organisation wide outage",
            "department wide outage", "department down", "department is down",
            "application down", "application is down", "application unavailable",
            "app down", "app is down", "production outage", "system unavailable",
            "network outage", "entire network down", "whole network down",
            "network is down", "network down", "no network connectivity",
            "lost network connectivity", "lost connectivity", "lost wi fi",
            "lost wifi", "wi fi is down", "wifi is down", "entire building offline",
            "entire system down", "whole system down", "system is down",
            "system down", "all services down", "all systems down",
            "everything is down", "server is down", "servers are down",
            "server down", "servers down", "production down",
            "production server down", "production server failure",
            "database outage", "major database outage", "service unavailable",
            "services unavailable", "cannot access internal servers",
            "cannot access business applications", "business applications unavailable",
            "business operations have stopped", "critical operations have stopped",
            "operations have stopped", "operations stopped", "all work stopped",
            "all work has stopped",
        ],
    },
    "wide_impact": {
        "description": "Impact spans a team, a department or the whole organisation",
        "phrases": [
            "entire organization", "whole organization", "entire organisation",
            "whole organisation", "entire company", "whole company",
            "company wide", "organization wide", "organisation wide",
            "all departments", "across all departments", "every department",
            "multiple departments", "several departments", "across departments",
            "department wide", "all employees", "everyone in the company", "the whole office",
            "entire office", "whole office", "entire building", "whole building",
            "all users", "all staff",
            "many users", "multiple users", "several users", "several employees",
            "several people", "whole department", "entire department",
            "finance department", "hr department", "it department",
            "sales department", "department", "other departments",
            "half the office", "whole team", "entire team",
            "my colleagues", "my teammates", "other employees",
            "employees in the", "nobody can", "no one can", "everyone is",
            # Whole-phrase forms stop a single sentence from being counted as
            # two independent evidence clusters.
            "everyone is locked out", "department unavailable", "team unavailable",
        ],
    },
    "blocked_work": {
        "description": "Normal work is blocked or important workflows are delayed",
        "phrases": [
            "cannot work", "can't work", "can not work", "unable to work",
            "work has stopped", "work stopped", "blocked", "blocker",
            "blocking my work", "cannot complete", "unable to complete",
            "cannot submit", "unable to submit", "important workflows",
            "workflows are delayed", "work has been delayed", "delayed",
            "deadline", "critical business operations", "operations have stopped",
        ],
    },
    "access_blocked": {
        "description": "The requester cannot reach a system needed for their work",
        "phrases": [
            "cannot log in", "can't log in", "cannot login", "unable to log in",
            "password reset", "locked out", "account locked", "access denied",
            "cannot access", "unable to access", "can't access",
            "everyone is locked out",
        ],
    },
    "degraded_service": {
        "description": "A real fault that degrades normal working for the requester",
        "phrases": [
            "not working", "isn't working", "is not working", "doesn't work",
            "does not work", "not responding", "not available", "unavailable",
            "cannot open", "can't open", "unable to open",
            "disconnect", "disconnects",
            "disconnecting", "intermittent", "occasionally", "very slow",
            "too slow", "crash", "crashes", "crashing", "freeze", "freezes",
            "freezing", "error", "errors", "fails", "failed", "broken",
            "cannot type", "department unavailable", "team unavailable",
        ],
    },
    "minor_impact": {
        "description": "Cosmetic or minor issue where normal work continues",
        "phrases": [
            "minor", "minor issue", "slightly", "slight", "misaligned",
            "alignment", "cosmetic", "cosmetically", "typo", "font", "icon",
            "working normally", "operating normally",
            "without interruption", "no interruption", "nothing is broken",
            "unaffected", "no impact", "limited impact", "non essential",
        ],
    },
    "workaround_present": {
        "description": "A usable workaround exists for the requester",
        "phrases": [
            "workaround", "work around", "temporarily use", "temporary use",
            "can reconnect", "reconnect after", "wired connection",
            "alternative connection", "alternative workaround", "alternative application",
            "alternative access", "alternative method", "alternative way",
            "can use an alternative", "alternative is available",
            "can still work", "still work",
            "i can continue", "it works sometimes", "inconvenient but",
            "not stopping my work",
        ],
    },
    "no_workaround": {
        "description": "No workaround or alternative connection is available",
        "phrases": [
            "no workaround", "without a workaround", "no alternative connection",
            "no alternative access", "no alternative method", "no alternative way",
            "no other way", "nothing else works", "cannot work around",
            "can't work around", "there is no alternative",
            "no alternative available", "no alternative is available",
            "no alternative exists", "no alternatives",
        ],
    },
    "urgent": {
        "description": "Explicit urgency stated by the requester",
        "phrases": [
            "urgent", "urgently", "asap", "immediately", "immediate intervention",
            "immediate attention", "urgent investigation", "right away",
            "time sensitive",
        ],
    },
    "business_critical": {
        "description": "A critical business function or production system is affected",
        "phrases": [
            "critical business", "critical operations", "production server",
            "production database", "production system", "production outage",
            "production orders", "payroll", "customer data",
            "core business", "essential company resources", "business applications",
        ],
    },
}


@dataclass(frozen=True)
class PriorityRules:
    """Immutable rule-set used by the priority engine."""

    keyword_tiers: Dict[str, Dict[str, Any]] = field(
        default_factory=lambda: json.loads(json.dumps(DEFAULT_KEYWORD_TIERS))
    )
    thresholds: Dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_THRESHOLDS)
    )
    modifiers: Dict[str, Dict[str, Any]] = field(
        default_factory=lambda: json.loads(json.dumps(DEFAULT_MODIFIERS))
    )
    base_score: int = 0
    #: Built-in rules require contextual evidence for High/Critical. Custom
    #: rule files opt out by default so existing deployments remain data-driven.
    enforce_severity_context: bool = True

    def score_to_priority(self, score: int) -> str:
        for priority in ("Critical", "High", "Medium"):
            threshold = self.thresholds.get(priority)
            if threshold is not None and score >= threshold:
                return priority
        return "Low"


# ---------------------------------------------------------------------------
# Rule loading (file / env override)
# ---------------------------------------------------------------------------
_DEFAULT_RULES: Optional[PriorityRules] = None


def _coerce_rules(
    raw: Dict[str, Any], *, enforce_severity_context: bool = True
) -> PriorityRules:
    """Validate an arbitrary mapping and coerce it into a ``PriorityRules``."""
    tiers: Dict[str, Dict[str, Any]] = {}
    for name, spec in (raw.get("keyword_tiers") or DEFAULT_KEYWORD_TIERS).items():
        if not isinstance(spec, dict):
            raise ValueError(f"keyword tier '{name}' must be an object")
        phrases = spec.get("phrases") or []
        if not isinstance(phrases, list):
            raise ValueError(f"keyword tier '{name}' -> 'phrases' must be a list")
        tiers[name] = {
            "weight": int(spec.get("weight", 0)),
            "description": spec.get("description", ""),
            "phrases": [str(p).lower() for p in phrases],
        }

    modifiers: Dict[str, Dict[str, Any]] = {}
    for name, spec in (raw.get("modifiers") or DEFAULT_MODIFIERS).items():
        if not isinstance(spec, dict):
            raise ValueError(f"modifier '{name}' must be an object")
        phrases = spec.get("phrases") or []
        modifiers[name] = {
            "delta": int(spec.get("delta", 0)),
            "description": spec.get("description", ""),
            "phrases": [str(p).lower() for p in phrases],
        }

    thresholds = {str(k): int(v) for k, v in (raw.get("thresholds") or DEFAULT_THRESHOLDS).items()}
    for key in thresholds:
        if key not in PRIORITY_SET:
            raise ValueError(f"threshold key '{key}' is not a valid priority")

    return PriorityRules(
        keyword_tiers=tiers,
        thresholds=thresholds,
        modifiers=modifiers,
        base_score=int(raw.get("base_score", 0)),
        enforce_severity_context=enforce_severity_context,
    )


def load_rules(path: Optional[str] = None) -> PriorityRules:
    """
    Return the active rule-set.

    A JSON file pointed at by ``PRIORITY_RULES_FILE`` (or *path*) overrides the
    built-in defaults. Invalid overrides are logged and ignored so that a typo
    can never take the helpdesk offline.
    """
    global _DEFAULT_RULES
    path = path or os.getenv("PRIORITY_RULES_FILE")
    if not path:
        if _DEFAULT_RULES is None:
            _DEFAULT_RULES = _coerce_rules({})
        return _DEFAULT_RULES

    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        rules = _coerce_rules(
            raw,
            enforce_severity_context=raw.get("enforce_severity_context") is True,
        )
        logger.info("Priority rules loaded from %s", path)
        return rules
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Could not load priority rules from %s (%s); using defaults", path, exc)
        if _DEFAULT_RULES is None:
            _DEFAULT_RULES = _coerce_rules({})
        return _DEFAULT_RULES


# ---------------------------------------------------------------------------
# Text handling
# ---------------------------------------------------------------------------
_WHITESPACE = re.compile(r"\s+")
_NON_WORD = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE = re.compile(r"\s{2,}")


def normalize_text(*parts: Optional[str]) -> str:
    """Lower-case, strip punctuation noise and collapse whitespace."""
    joined = " ".join(p for p in parts if p)
    joined = _WHITESPACE.sub(" ", joined).strip().lower()
    joined = _NON_WORD.sub(" ", joined)
    return _MULTI_SPACE.sub(" ", joined).strip()


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase.strip())
    return re.compile(rf"(?<!\w){escaped}(?!\w)")


def _match_phrases(text: str, phrases: Iterable[str]) -> List[str]:
    hits: List[str] = []
    for phrase in phrases:
        phrase = phrase.strip().lower()
        if not phrase:
            continue
        if _phrase_pattern(phrase).search(text):
            hits.append(phrase)
    return hits


# ---------------------------------------------------------------------------
# Severity assessment helpers
# ---------------------------------------------------------------------------
def detect_severity_signals(text: str) -> Dict[str, List[str]]:
    """Return the severity signals present in *normalised* ticket text.

    ``no_workaround`` wins over ``workaround_present``: a sentence such as
    "no alternative connection is available" must not be read as having a
    workaround just because it contains the words "alternative connection".
    """
    detected: Dict[str, List[str]] = {}
    for name, spec in DEFAULT_SEVERITY_SIGNALS.items():
        hits = _match_phrases(text, spec.get("phrases", []))
        if hits:
            detected[name] = hits

    if detected.get("no_workaround"):
        detected.pop("workaround_present", None)
    return detected


def _context_clusters(text: str, signals: Dict[str, List[str]]) -> List[Dict[str, Any]]:
    """Group overlapping phrase matches into independent evidence clusters.

    A phrase such as "company wide outage" matches both scope and availability
    signals, but it is still only *one* report. Counting by textual span stops
    that single phrase from masquerading as several independent facts.
    """
    spans: List[Tuple[int, int, str]] = []
    for name, phrases in signals.items():
        if name == "non_incident":
            continue
        for phrase in phrases:
            for match in _phrase_pattern(phrase).finditer(text):
                spans.append((match.start(), match.end(), name))

    clusters: List[Dict[str, Any]] = []
    for start, end, name in sorted(spans):
        if clusters and start <= clusters[-1]["end"]:
            cluster = clusters[-1]
            cluster["end"] = max(cluster["end"], end)
            cluster["signals"].add(name)
        else:
            clusters.append({"start": start, "end": end, "signals": {name}})
    return clusters


def _has_separate_no_workaround(clusters: List[Dict[str, Any]]) -> bool:
    """Require "no workaround" to be stated apart from the outage/scope facts."""
    impact_signals = {
        "complete_outage", "total_outage", "org_wide_impact", "wide_impact",
        "blocked_work", "access_blocked", "degraded_service", "business_critical",
    }
    has_no_workaround = any(
        "no_workaround" in cluster["signals"] for cluster in clusters
    )
    has_separate_impact = any(
        "no_workaround" not in cluster["signals"]
        and bool(cluster["signals"] & impact_signals)
        for cluster in clusters
    )
    return has_no_workaround and has_separate_impact


def assess_severity_band(
    signals: Dict[str, List[str]], text: str = ""
) -> Optional[str]:
    """
    Map detected impact signals to one priority band, or ``None`` when the text
    gives no independent evidence either way.

    High and Critical need more than one independent evidence cluster. A single
    phrase that happens to contain both a scope word and an availability word
    stays in Medium. Questions, definitions and hypothetical examples are
    treated as non-incidents. Urgency alone is never a High or Critical signal.
    """
    if not signals:
        return None

    has = lambda name: bool(signals.get(name))  # noqa: E731 - local readability
    if has("non_incident"):
        return "Low"

    minor = has("minor_impact")
    outage = has("complete_outage")
    wide = has("wide_impact")
    org_wide = has("org_wide_impact")
    total = has("total_outage")
    blocked = has("blocked_work")
    access_blocked = has("access_blocked")
    degraded = has("degraded_service")
    workaround = has("workaround_present")
    no_workaround = has("no_workaround")
    urgent = has("urgent")
    business_critical = has("business_critical")

    clusters = _context_clusters(text, signals) if text else []
    independent = len(clusters)

    # Minor/cosmetic wording caps the ticket at Low only when the text does not
    # also describe blocked work or a lost service. "Other teams are fine" must
    # not de-escalate a department that is completely blocked.
    if minor and not (outage or blocked or business_critical or (wide and degraded)):
        return "Low"

    # Critical needs extensive scope or a total service loss, independently
    # corroborated, and either an explicit absent workaround or a total outage
    # that is already blocking normal work. One isolated phrase is not enough.
    critical_scope = total or org_wide or (
        business_critical and (blocked or access_blocked or outage)
    )
    if (
        outage
        and critical_scope
        and independent >= 2
        and not workaround
        and (
            (no_workaround and _has_separate_no_workaround(clusters))
            or (total and (wide or blocked or org_wide))
        )
    ):
        return "Critical"

    # High needs significant disruption: multiple users/department/business
    # function plus a real fault, corroborated by independent text. Urgency can
    # only escalate an existing access/impact fault, never a bare request.
    if independent >= 2 and (
        (outage and (wide or blocked or access_blocked or business_critical or org_wide))
        or (wide and (blocked or degraded or access_blocked) and not workaround)
        or (urgent and (blocked or degraded or access_blocked or business_critical))
    ):
        return "High"

    # Medium: a genuine fault for an individual, with or without a workaround.
    if degraded or blocked or access_blocked:
        return "Medium"
    return None


def _band_bounds(rules: PriorityRules) -> Dict[str, Tuple[int, Optional[int]]]:
    """Score range belonging to each band, derived from the active thresholds."""
    medium = int(rules.thresholds.get("Medium", 25))
    high = int(rules.thresholds.get("High", 60))
    critical = int(rules.thresholds.get("Critical", 100))
    return {
        "Low": (rules.base_score, medium - 1),
        "Medium": (medium, high - 1),
        "High": (high, critical - 1),
        "Critical": (critical, None),
    }


def _clamp_to_band(score: int, band: Optional[str], rules: PriorityRules) -> int:
    """Keep keyword-only scores below High and contextual scores inside their band."""
    if not rules.enforce_severity_context:
        return score
    if band is None:
        # No combination of impact signals was found. Legacy keyword tiers can
        # still explain Low/Medium, but must never decide High/Critical alone.
        return min(score, int(rules.thresholds.get("High", 60)) - 1)
    lower, upper = _band_bounds(rules)[band]
    if upper is not None and lower > upper:  # defensive: odd custom thresholds
        return score
    clamped = max(lower, score)
    return clamped if upper is None else min(clamped, upper)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def predict_priority(
    text: str = "",
    title: str = "",
    description: str = "",
    rules: Optional[PriorityRules] = None,
) -> Dict[str, Any]:
    """
    Assign a priority to a ticket.

    Parameters
    ----------
    text:
        Optional convenience argument - if supplied and *title*/*description*
        are empty it is treated as the description.
    title, description:
        Raw ticket text. Both are analysed, because employees often put the
        severity only in the title ("URGENT - cannot work").
    rules:
        Rule-set override. Defaults to the cached rules loaded from
        ``PRIORITY_RULES_PATH``; passing an explicit set is what lets the test
        suite exercise the engine against a known configuration.

    Returns
    -------
    dict
        ``{"priority": "High", ...}`` plus the audit trail (``score``,
        ``matched_keywords``, ``matched_modifiers``, ``severity_band`` and
        ``severity_signals``) so the UI and the viva can show exactly *why* a
        priority was chosen.

    The dict shape is deliberately a superset of the SRS contract
    ``{"priority": "High"}``.
    """
    rules = rules or load_rules()
    raw_text = " ".join(p for p in (text, title, description) if p)
    normalized = normalize_text(raw_text)

    if not normalized:
        return {
            "priority": "Low",
            "score": rules.base_score,
            "base_score": rules.base_score,
            "matched_keywords": [],
            "matched_modifiers": [],
            "severity_band": None,
            "severity_signals": {},
            "explanation": "No text supplied; defaulted to Low priority.",
        }

    matched_keywords: List[str] = []
    keyword_score = 0
    for tier_name in ("critical", "high", "medium", "low"):
        tier = rules.keyword_tiers.get(tier_name)
        if not tier:
            continue
        hits = _match_phrases(normalized, tier.get("phrases", []))
        if hits:
            keyword_score += int(tier["weight"])
            matched_keywords.extend(hits)

    matched_modifiers: List[str] = []
    modifier_score = 0
    for mod_name, spec in rules.modifiers.items():
        hits = _match_phrases(normalized, spec.get("phrases", []))
        if hits:
            modifier_score += int(spec["delta"])
            matched_modifiers.extend(hits)

    score = rules.base_score + keyword_score + modifier_score

    # Pure how-to / information requests are informational even when they
    # contain words such as "cannot" or "error".
    if DEFAULT_NEGATIVE_PATTERN.search(normalized):
        score = min(score, rules.thresholds.get("Medium", 25) - 1)

    # Independent severity assessment: impact decides the band, keyword
    # evidence decides where inside that band the score lands.
    severity_signals = detect_severity_signals(normalized)
    severity_band = assess_severity_band(severity_signals, normalized)
    score = _clamp_to_band(score, severity_band, rules)

    priority = rules.score_to_priority(score)

    severity_terms = [
        phrase for phrases in severity_signals.values() for phrase in phrases
    ]
    explanation = _build_explanation(
        priority, score, matched_keywords, matched_modifiers, severity_band, severity_terms
    )
    return {
        "priority": priority,
        "score": score,
        "base_score": rules.base_score,
        "keyword_score": keyword_score,
        "modifier_score": modifier_score,
        "matched_keywords": matched_keywords,
        "matched_modifiers": matched_modifiers,
        "severity_band": severity_band,
        "severity_signals": severity_signals,
        "explanation": explanation,
    }


def _build_explanation(
    priority: str,
    score: int,
    keywords: List[str],
    modifiers: List[str],
    severity_band: Optional[str] = None,
    severity_terms: Optional[List[str]] = None,
) -> str:
    """Human readable one-liner describing the decision."""
    severity_terms = severity_terms or []
    if not keywords and not modifiers and not severity_terms:
        return f"No priority keywords detected, defaulted to {priority}."

    seen: List[str] = []
    for term in severity_terms + keywords + modifiers:
        if term not in seen:
            seen.append(term)
    shown = ", ".join(f"'{term}'" for term in seen[:6])
    if len(seen) > 6:
        shown += f" (+{len(seen) - 6} more)"
    band_note = f" [{severity_band} impact assessed]" if severity_band else ""
    return f"Scored {score} from: {shown}{band_note} -> {priority}."


def priority_is_valid(priority: str) -> bool:
    """Validate a priority string against the allowed database values."""
    return isinstance(priority, str) and priority in PRIORITY_SET
