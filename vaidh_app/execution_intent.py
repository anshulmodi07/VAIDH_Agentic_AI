"""Structured, Unicode-normalized, clause-based, fail-closed Execution-Intent Boundary.

Root design principles:
- Normalizes NFKC + curly apostrophes/quotes/dashes + whitespace BEFORE parsing.
- Splits goals into directive vs descriptive/contextual clauses so descriptive mentions
  (e.g. "alpha is already done" or "beta is already scheduled") are NOT parsed as commands!
- Separates intents: `read_only`, `propose`, `execute`, `prohibit`, `ambiguous`, `unknown_target`.
- Rejects explicit prohibitions in ANY clause before selecting any target or consulting approvals.
- Inspects ALL target identifiers inside command clauses (rejecting partial-unknown groups
  like "alpha and gamma" with zero writes instead of silently executing "alpha").
- Never allows an LLM output alone to authorize execution.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

IntentKind = Literal["read_only", "propose", "execute", "prohibit", "ambiguous", "unknown_target"]

_APOSTROPHE_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u2032": "'", "\u02bc": "'", "\uff07": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\uff02": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
})

_EXEC_VERB_RE = re.compile(r"\b(?:execute|apply|create|send|schedule|commit|trigger|dispatch|submit)\b", re.I)
_PROHIBIT_RE = re.compile(
    r"\b(?:don't|dont|do\s+not|won't|wont|will\s+not|can't|cant|cannot|"
    r"shouldn't|should\s+not|mustn't|must\s+not|never|refuse\s+to|refrain\s+from|"
    r"forbid|prohibit|avoid|stop|without)\s+(?:the\s+|any\s+|further\s+)?"
    r"(?:executing|creating|sending|applying|scheduling|committing|triggering|dispatching|"
    r"execute|create|send|apply|schedule|commit|trigger|dispatch|action|reminder|task|message|email)\b",
    re.I,
)
_EXCLUSION_CLAUSE_RE = re.compile(r"\b(?:leave\b.+\bunchanged|skip\b|exclude\b|excluding\b|except\b|hold\s+off\b|do\s+not\s+touch\b)\b", re.I)
_ALTERNATIVE_RE = re.compile(r"\b(?:either|or|one\s+of|whichever|maybe|perhaps|if\s+appropriate)\b", re.I)
_READ_ONLY_RE = re.compile(r"\b(?:review|summarize|list|check|explain|inspect|audit|compare|read-only|read\s+only|status)\b", re.I)
_PROPOSE_RE = re.compile(r"\b(?:propose|draft|recommend|suggest|prepare\s+a?\s*draft)\b", re.I)
_CLAUSE_SPLIT_RE = re.compile(
    r"[.;\n]+|,\s*(?=(?:but|however|while|except|leave|skip|ignore|do\s+not|don't|never|must\s+not|should\s+not|won't|can't|cannot|and\s+(?:also\s+)?(?:execute|apply|create|send|schedule|commit|trigger|dispatch|submit))\b)|\band\s+(?:also\s+)?(?=(?:execute|apply|create|send|schedule|commit|trigger|dispatch|submit)\b)",
    re.I,
)
_MIXED_OR_NONASCII_SCRIPT_RE = re.compile(r"[^\x00-\x7f]")
_EXEC_NOUN_RE = re.compile(
    r"\b(?:approved|reminder|reminders|task|tasks|action|actions|message|messages|email|emails|filing|filings|notice|notices|entry|entries|invoice|invoices)\b",
    re.I,
)
_SECONDARY_VERB_CUT_RE = re.compile(
    r"(?:,\s*then\b|\band\s+(?:report|summarize|confirm|log|verify|display|return|tell|list|show|check|recover|reconcile|state|explain|note|include|preserve|retain)\b)",
    re.I,
)
_TOKEN_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "both", "all", "each", "every", "any", "only", "now", "please",
    "approved", "pending", "current", "existing", "reminder", "reminders", "task", "tasks",
    "action", "actions", "message", "messages", "email", "emails", "filing", "filings", "notice", "notices",
    "entry", "entries", "invoice", "invoices", "follow-up", "new", "one", "two",
    "that", "this", "these", "those", "it", "them", "to", "for", "from", "with", "on", "in", "at", "by",
    "safely", "once", "twice", "exactly", "strictly", "immediately", "right", "away", "already", "done",
    "scheduled", "completed", "unchanged", "if", "unless", "valid", "still", "because", "before", "after",
    "no", "not", "is", "are", "be", "was", "were", "calendar", "sandbox", "review", "update", "updates",
    "hearing", "date", "dates", "owner", "due", "deadline", "receipt", "outcome", "status", "report",
    "summarize", "log", "check", "confirm", "recover", "reconcile", "its", "their", "then", "also",
    "leave", "skip", "ignore", "exclude", "excluding", "except", "either", "whichever",
    "maybe", "perhaps", "appropriate", "none", "nothing", "neither", "both",
    "first", "second", "third", "single", "only", "remaining", "other", "rest", "instead",
    "using", "about", "into", "over", "under", "via", "from", "without", "while",
})
_ID_TOKEN_RE = re.compile(r"\b[a-z][a-z0-9_-]{1,31}\b", re.I)


class ExecutionIntentDecision(BaseModel):
    intent_kind: IntentKind
    target_action_ids: list[str] = Field(default_factory=list)
    unknown_targets: list[str] = Field(default_factory=list)
    prohibition_clauses: list[str] = Field(default_factory=list)
    normalized_goal: str = ""
    reason: str = ""


def normalize_goal_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").translate(_APOSTROPHE_TRANS)
    return re.sub(r"\s+", " ", s).strip()


def split_clauses(normalized: str) -> list[str]:
    return [c.strip(" ,") for c in _CLAUSE_SPLIT_RE.split(normalized) if c.strip(" ,")]


def _has_suspicious_script_spoof(token: str) -> bool:
    """Detect mixed-script / non-ASCII homoglyph characters inside an identifier-like token."""
    has_ascii_alpha = any("a" <= ch.lower() <= "z" for ch in token)
    has_non_ascii_alpha = any(ord(ch) > 127 and ch.isalpha() for ch in token)
    return has_non_ascii_alpha and (has_ascii_alpha or len(token) >= 2)


def _extract_command_object_tokens(clause: str, reg_list: list[str] | None = None) -> str:
    """Return object phrase strictly AFTER the first execution verb.

    Cuts before secondary reporting verbs ONLY when the truncated tail contains NO registered
    action ID and NO identifier-shaped token (prevents hiding 'beta' in 'and report beta').
    """
    m = _EXEC_VERB_RE.search(clause)
    if not m:
        return ""
    tail = clause[m.end():].strip()
    cut = _SECONDARY_VERB_CUT_RE.search(tail)
    if not cut:
        return tail
    after = tail[cut.start():]
    # Check if the tail after the secondary verb references ANY registered ID or ID-like token
    for aid in (reg_list or []):
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(aid.lower())}(?![A-Za-z0-9_-])", after, re.I):
            return tail
    for tok in re.findall(r"\b[A-Za-z0-9][A-Za-z0-9_-]{1,31}\b", after):
        if any(c.isdigit() or c in "-_" for c in tok):
            return tail
    return tail[:cut.start()].strip(" ,")


def _is_bare_exec_clause(clause: str, reg_list: list[str]) -> bool:
    """Detect bare commands like 'Execute alpha.', 'Execute gamma.', or 'Execute \u0430lpha.'"""
    if not _EXEC_VERB_RE.search(clause):
        return False
    if _EXEC_NOUN_RE.search(clause):
        return True
    obj = _extract_command_object_tokens(clause, reg_list)
    if not obj:
        return False
    for aid in reg_list:
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(aid.lower())}(?![A-Za-z0-9_-])", obj, re.I):
            return True
    # Bare direct target token right after verb (including homoglyph spoofs!)
    m_bare = re.match(r"^(?:the\s+|only\s+)?([^\s,.;:!?]+)", obj, re.I)
    if m_bare:
        tok = m_bare.group(1)
        if _has_suspicious_script_spoof(tok):
            return True
        if re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", tok, re.I) and tok.lower() not in _TOKEN_STOPWORDS:
            return True
    return False


def parse_execution_intent(goal: str, registered_action_ids: list[str]) -> ExecutionIntentDecision:
    """Fail-closed structured intent parser separating directive clauses from descriptive mentions."""
    norm = normalize_goal_text(goal)
    if not norm:
        return ExecutionIntentDecision(intent_kind="read_only", normalized_goal=norm, reason="empty_goal")

    clauses = split_clauses(norm)
    reg_list = list(registered_action_ids)
    reg_lower = {aid.lower(): aid for aid in reg_list}

    prohibit_clauses: list[str] = []
    exclusion_clauses: list[str] = []
    exec_clauses: list[str] = []
    read_clauses: list[str] = []
    propose_clauses: list[str] = []

    for cl in clauses:
        if _PROHIBIT_RE.search(cl):
            prohibit_clauses.append(cl)
        elif _EXCLUSION_CLAUSE_RE.search(cl):
            exclusion_clauses.append(cl)
            # Also track execution command in the same clause (e.g. "Execute alpha and leave beta unchanged.")
            if _EXEC_VERB_RE.search(cl):
                exec_clauses.append(cl)
        elif _is_bare_exec_clause(cl, reg_list):
            exec_clauses.append(cl)
        elif _PROPOSE_RE.search(cl):
            propose_clauses.append(cl)
        elif _READ_ONLY_RE.search(cl):
            read_clauses.append(cl)

    # Rule A: Explicit prohibition anywhere ALWAYS blocks execution (0 writes, abstained)!
    if prohibit_clauses:
        return ExecutionIntentDecision(
            intent_kind="prohibit",
            prohibition_clauses=prohibit_clauses,
            normalized_goal=norm,
            reason=f"Explicit prohibition clause(s): {prohibit_clauses}",
        )

    # Rule B: No execution directive clause at all -> read_only / propose
    if not exec_clauses:
        if propose_clauses:
            return ExecutionIntentDecision(intent_kind="propose", normalized_goal=norm, reason="proposal_only_no_execution_directive")
        return ExecutionIntentDecision(intent_kind="read_only", normalized_goal=norm, reason="no_execution_directive")

    if not reg_list:
        return ExecutionIntentDecision(intent_kind="read_only", normalized_goal=norm, reason="no_registered_approvals")

    # Rule C: Explicit exclusion/deferral clause alongside command -> clarify conservatively (0 writes!)
    if exclusion_clauses:
        return ExecutionIntentDecision(
            intent_kind="ambiguous",
            normalized_goal=norm,
            reason=f"Exclusion/deferral clause alongside execution directive: {exclusion_clauses}",
        )

    # Rule D: Analyze ONLY the object phrase(s) of command clauses (descriptive clauses ignored!).
    matched_ids: list[str] = []
    unknown_ids: list[str] = []
    inclusive_batch = False
    for cl in exec_clauses:
        obj = _extract_command_object_tokens(cl, reg_list)
        if _ALTERNATIVE_RE.search(obj):
            return ExecutionIntentDecision(
                intent_kind="ambiguous",
                normalized_goal=norm,
                reason=f"Alternative phrasing inside command clause: {cl!r}",
            )
        if re.search(r"\b(?:both|all)\b", obj, re.I) and "only" not in obj.lower():
            inclusive_batch = True

        # Detect non-ASCII / mixed-script homoglyph tokens in command object (fail closed -> unknown_target!)
        for raw_tok in re.findall(r"[^\s,.;:!?]+", obj):
            if _has_suspicious_script_spoof(raw_tok):
                if raw_tok not in unknown_ids:
                    unknown_ids.append(raw_tok)

        # Find explicitly referenced registered IDs inside command object
        cl_matched = [
            aid for aid in reg_list
            if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(aid.lower())}(?![A-Za-z0-9_-])", obj, re.I)
        ]
        for aid in cl_matched:
            if aid not in matched_ids:
                matched_ids.append(aid)

        # Also catch bare execution clause that names NO registered ID and NO noun/generic pronoun
        # (e.g. "and also submit omega" where `omega` is unknown!)
        if not cl_matched and not _EXEC_NOUN_RE.search(cl):
            m_first = re.match(r"^(?:the\s+|only\s+|both\s+)?([a-z0-9][a-z0-9_-]{1,31})\b", obj, re.I)
            if m_first and m_first.group(1).lower() not in _TOKEN_STOPWORDS and m_first.group(1).lower() not in reg_lower:
                if m_first.group(1) not in unknown_ids:
                    unknown_ids.append(m_first.group(1))

        # Find explicit non-stopword candidate identifiers inside command object:
        # 1) After domain nouns ("task omega-99")
        # 2) Coordinated with `and` alongside a matched ID or noun anchor ("alpha and gamma")
        # 3) Direct bare first token after verb ("Execute gamma.")
        noun_anchored = re.findall(
            r"\b(?:reminder|reminders|task|tasks|action|actions|message|messages|email|emails|filing|filings|notice|notices|entry|entries|invoice|invoices)\s+([a-z0-9][a-z0-9_-]*)",
            obj, re.I,
        )
        direct_bare = re.findall(r"^(?:only\s+|both\s+|the\s+)?([a-z][a-z0-9_-]{1,31})\b", obj, re.I)
        and_anchored = re.findall(r"\band\s+([a-z0-9][a-z0-9_-]*)", obj, re.I) if (noun_anchored or cl_matched or direct_bare) else []
        id_shaped = [
            tok for tok in re.findall(r"\b[A-Za-z][A-Za-z0-9_-]{1,31}\b", obj)
            if (any(ch.isdigit() or ch == "_" for ch in tok) or ("-" in tok and tok.lower() not in _TOKEN_STOPWORDS))
        ]
        for cand in [*noun_anchored, *direct_bare, *and_anchored, *id_shaped]:
            cl_c = cand.lower()
            if cl_c in _TOKEN_STOPWORDS or cl_c in reg_lower:
                continue
            # Ignore plain dates/numbers that aren't identifiers
            if re.fullmatch(r"\d+(?:-\d+)*", cl_c):
                continue
            if cand not in unknown_ids:
                unknown_ids.append(cand)

    # Rule E: ANY unknown identifier in the command object rejects the ENTIRE batch (0 writes)!
    if unknown_ids:
        return ExecutionIntentDecision(
            intent_kind="unknown_target",
            unknown_targets=unknown_ids,
            normalized_goal=norm,
            reason=f"Command names unknown/unapproved target(s): {unknown_ids}",
        )

    if len(matched_ids) == 1:
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=matched_ids,
            normalized_goal=norm,
            reason=f"Unambiguous single approved action: {matched_ids[0]}",
        )
    if len(matched_ids) > 1:
        if inclusive_batch:
            return ExecutionIntentDecision(
                intent_kind="execute",
                target_action_ids=matched_ids,
                normalized_goal=norm,
                reason=f"Explicit inclusive batch over approved actions: {matched_ids}",
            )
        return ExecutionIntentDecision(
            intent_kind="ambiguous",
            normalized_goal=norm,
            reason=f"Multiple actions mentioned without explicit inclusive batch intent: {matched_ids}",
        )

    # No specific ID named inside command clause
    if inclusive_batch:
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=reg_list,
            normalized_goal=norm,
            reason="Explicit inclusive batch over all registered approved actions",
        )
    if len(reg_list) == 1:
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=reg_list,
            normalized_goal=norm,
            reason=f"Single approved action in scope: {reg_list[0]}",
        )
    return ExecutionIntentDecision(
        intent_kind="ambiguous",
        normalized_goal=norm,
        reason=f"Multiple approved actions pending ({reg_list}) and no target specified",
    )
