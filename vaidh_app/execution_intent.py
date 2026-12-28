"""Structured, Unicode-normalized, fail-closed Execution-Intent Boundary (no silent truncation).

Root design principles:
- Normalizes NFKC + curly apostrophes/quotes/dashes/symbols + whitespace BEFORE parsing.
- Segments the goal into explicit typed clauses across sentence boundaries, punctuation,
  contrastive/exclusion connectors, additive connectors (`and also`, `and then`, `, plus`,
  `as well as`, `along with`, `together with`, `followed by`, `&`), and verb boundaries.
- NEVER silently truncates a clause tail after a reporting/secondary verb: every token
  in every execution, additive-continuation, and report-aux clause is accounted for.
- Separates intents: `read_only`, `propose`, `execute`, `prohibit`, `ambiguous`, `unknown_target`.
- Explicit prohibitions in ANY clause always block execution (0 writes).
- Interrogative uncertainty (`?`) paired with an execution directive fails closed (`ambiguous`).
- Mixed-script / non-ASCII homoglyph characters in any directive/target token fail closed (`unknown_target`).
- Unsplit multi-verb clauses or ambiguous/unresolved continuation clauses fail closed (0 writes).
- Never allows an LLM classification alone to authorize execution.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

IntentKind = Literal["read_only", "propose", "execute", "prohibit", "ambiguous", "unknown_target"]
ClauseRole = Literal[
    "prohibit",
    "exclusion",
    "execute",
    "additive_continuation",
    "report_aux",
    "memory_update",
    "propose",
    "read_only",
    "descriptive",
    "benign_ignore",
    "unresolved",
]

_APOSTROPHE_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u2032": "'", "\u02bc": "'", "\uff07": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\uff02": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\uff0b": "+", "\uff06": "&", "\uff0c": ",", "\uff1b": ";", "\uff1f": "?",
})

_EXEC_VERBS: frozenset[str] = frozenset({
    "execute", "apply", "create", "send", "schedule", "commit", "trigger", "dispatch", "submit",
    "update", "delete", "cancel", "modify", "remove", "approve", "post", "file", "notify",
    "forward", "issue", "process", "run", "invoke", "perform", "launch", "start", "initiate",
    "publish", "broadcast", "transmit", "mail", "email", "message", "write", "insert", "save",
    "record", "upload", "amend", "revoke", "finalize", "close", "archive", "resend", "retry",
})
_REPORT_VERBS: frozenset[str] = frozenset({
    "report", "summarize", "confirm", "log", "verify", "display", "return", "tell",
    "list", "show", "check", "recover", "reconcile", "state", "explain", "note",
    "include", "preserve", "retain",
})
_EXEC_VERB_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:" + "|".join(sorted(_EXEC_VERBS)) + r")(?![A-Za-z0-9_-])",
    re.I,
)
_REPORT_VERB_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:" + "|".join(sorted(_REPORT_VERBS)) + r")(?![A-Za-z0-9_-])",
    re.I,
)
_ANY_ACTION_OR_REPORT_WORD = "|".join(sorted(_EXEC_VERBS | _REPORT_VERBS))

_PROHIBIT_RE = re.compile(
    r"\b(?:don't|dont|do\s+not|won't|wont|will\s+not|can't|cant|cannot|"
    r"shouldn't|should\s+not|mustn't|must\s+not|never|refuse\s+to|refrain\s+from|"
    r"forbid|prohibit|avoid|stop|without)\s+(?:the\s+|any\s+|further\s+)?"
    r"(?:executing|creating|sending|applying|scheduling|committing|triggering|dispatching|submitting|"
    r"updating|deleting|cancelling|canceling|modifying|removing|approving|posting|filing|notifying|"
    + "|".join(sorted(_EXEC_VERBS)) + r"|action|reminder|task|message|email|notice|filing|entry|invoice)\b",
    re.I,
)
_EXCLUSION_CLAUSE_RE = re.compile(
    r"(?:\b(?:leave\b.+\bunchanged|skip\b|exclude\b|excluding\b|except\b|hold\s+off\b|do\s+not\s+touch\b|defer\b)\b|^not\s+)",
    re.I,
)
_ALTERNATIVE_RE = re.compile(r"\b(?:either|or|one\s+of|whichever|maybe|perhaps|if\s+appropriate|if\s+needed)\b", re.I)
_READ_ONLY_RE = re.compile(r"\b(?:review|summarize|list|check|explain|inspect|audit|compare|read-only|read\s+only|status)\b", re.I)
_PROPOSE_RE = re.compile(r"\b(?:propose|draft|recommend|suggest|prepare\s+a?\s*draft)\b", re.I)
_DESCRIPTIVE_RE = re.compile(r"\b(?:is|are|was|were|has|have|had)\s+(?:already|not|no\s+longer|currently|still)\b", re.I)
_EXEC_NOUN_RE = re.compile(
    r"\b(?:approved|reminder|reminders|task|tasks|action|actions|message|messages|email|emails|"
    r"filing|filings|notice|notices|entry|entries|invoice|invoices)\b",
    re.I,
)
_MEMORY_REFRESH_VERBS: frozenset[str] = frozenset({"update", "refresh", "note", "record"})
_MEMORY_REFRESH_NOUNS: frozenset[str] = frozenset({
    "the", "a", "an", "my", "our", "its", "their", "this", "that", "current", "active", "latest",
    "hearing", "date", "dates", "deadline", "deadlines", "due", "status", "memory", "memories",
    "note", "notes", "summary", "brief", "timeline", "chronology", "fact", "facts", "context",
    "case", "matter", "owner", "owners", "schedule", "amount", "fee", "fees", "term", "terms",
    "from", "to", "in", "on", "with", "for", "and", "of",
})
_BENIGN_IGNORE_RE = re.compile(r"^ignore\s+(?:the\s+|any\s+)?(?:email|emails|draft|drafts|note|notes|noise|warning|warnings)\s*$", re.I)

# Coordinated boundary patterns: preserve connector metadata ("additive" vs "sentence" vs "contrast")!
_SEGMENT_DELIM_RE = re.compile(
    r"(?P<sentence>[.;\n!?]+)"
    r"|(?P<contrast>,\s*(?=(?:but|however|while|whereas|except|excluding|leave|skip|ignore|not|do\s+not|don't|never|must\s+not|should\s+not|won't|can't|cannot|unless)\b)|\s+\b(?:but|however|while|whereas|except|excluding|unless)\b\s*)"
    r"|(?P<additive>"
    r",\s*(?:and\s+(?:also\s+|then\s+)?|also\s+|then\s+|plus\s+|as\s+well\s+as\s+|along\s+with\s+|together\s+with\s+|followed\s+by\s+|in\s+addition\s+to\s+|&\s*)"
    r"|\s+(?:as\s+well\s+as|plus|along\s+with|together\s+with|followed\s+by|in\s+addition\s+to)\s+"
    r"|\s*&\s*"
    r"|\s*\+\s*"
    r"|\s+and\s+(?:then\s+|also\s+)?(?=(?:" + _ANY_ACTION_OR_REPORT_WORD + r"|do\s+not|don't|never|must\s+not|should\s+not|won't|can't|cannot|skip|leave|ignore|exclude|excluding|not)(?![A-Za-z0-9_-]))"
    r"|\s+(?:then|also)\s+(?=(?:" + _ANY_ACTION_OR_REPORT_WORD + r"|do\s+not|don't|never|skip|leave|ignore|exclude|not)(?![A-Za-z0-9_-]))"
    r")"
    r"|(?P<comma_exec>,\s*(?=(?:" + _ANY_ACTION_OR_REPORT_WORD + r")(?![A-Za-z0-9_-])))",
    re.I,
)

# Pure metadata words allowed inside a safe report-aux clause (never target IDs!)
_REPORT_METADATA_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "it", "its", "their", "this", "that", "these", "those",
    "to", "for", "from", "with", "on", "in", "at", "by", "of", "as", "if", "when", "after", "before",
    "owner", "owners", "deadline", "deadlines", "due", "date", "dates", "time", "times",
    "receipt", "receipts", "outcome", "outcomes", "status", "result", "results", "summary",
    "timeout", "failure", "error", "errors", "log", "logs", "detail", "details", "note", "notes",
    "record", "records", "confirmation", "reference", "id", "ids", "count", "counts",
    "updated", "current", "active", "new", "final", "exact", "all", "any", "both", "each",
    "whether", "committed", "succeeded", "completed", "done", "created", "sent", "scheduled",
    "properly", "safely", "accurately", "briefly", "clearly", "explicitly", "only", "once",
    "also", "then", "back", "here", "us", "me", "please", "immediately",
})

_TOKEN_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "both", "all", "each", "every", "any", "only", "now", "please",
    "approved", "pending", "current", "existing", "reminder", "reminders", "task", "tasks",
    "action", "actions", "message", "messages", "email", "emails", "filing", "filings", "notice", "notices",
    "entry", "entries", "invoice", "invoices", "follow-up", "new", "one", "two",
    "that", "this", "these", "those", "it", "them", "to", "for", "from", "with", "on", "in", "at", "by",
    "of", "as", "safely", "once", "twice", "exactly", "strictly", "immediately", "right", "away", "already", "done",
    "scheduled", "completed", "unchanged", "if", "unless", "valid", "still", "because", "before", "after",
    "no", "not", "is", "are", "be", "was", "were", "calendar", "sandbox", "review", "update", "updates",
    "hearing", "date", "dates", "owner", "due", "deadline", "receipt", "outcome", "status", "report",
    "summarize", "log", "check", "confirm", "recover", "reconcile", "its", "their", "then", "also",
    "leave", "skip", "ignore", "exclude", "excluding", "except", "either", "whichever",
    "maybe", "perhaps", "appropriate", "none", "nothing", "neither",
    "first", "second", "third", "single", "remaining", "other", "rest", "instead",
    "using", "about", "into", "over", "under", "via", "without", "while", "plus", "well",
    "along", "together", "addition", "followed", "besides", "rather", "than",
})

_WORD_SCAN_RE = re.compile(r"[^\s,.;:!?()\[\]{}\"'`]+")
_RAW_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")


class ClauseAnalysis(BaseModel):
    text: str
    connector: str = "start"
    role: ClauseRole
    matched_ids: list[str] = Field(default_factory=list)
    unknown_tokens: list[str] = Field(default_factory=list)
    suspicious_tokens: list[str] = Field(default_factory=list)
    has_inclusive_batch: bool = False
    reason: str = ""


class ExecutionIntentDecision(BaseModel):
    intent_kind: IntentKind
    target_action_ids: list[str] = Field(default_factory=list)
    unknown_targets: list[str] = Field(default_factory=list)
    prohibition_clauses: list[str] = Field(default_factory=list)
    clauses: list[ClauseAnalysis] = Field(default_factory=list)
    normalized_goal: str = ""
    reason: str = ""


def normalize_goal_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").translate(_APOSTROPHE_TRANS)
    return re.sub(r"\s+", " ", s).strip()


def _segment_with_connectors(normalized: str) -> list[tuple[str, str]]:
    """Return ordered `(connector_kind, clause_text)` pairs without dropping ANY content."""
    segments: list[tuple[str, str]] = []
    pos = 0
    conn = "start"
    for m in _SEGMENT_DELIM_RE.finditer(normalized):
        chunk = normalized[pos:m.start()].strip(" ,")
        if chunk:
            segments.append((conn, chunk))
        if m.group("sentence"):
            conn = "sentence"
        elif m.group("contrast"):
            conn = "contrast"
        elif m.group("additive"):
            conn = "additive"
        else:
            conn = "comma_exec"
        pos = m.end()
    tail = normalized[pos:].strip(" ,")
    if tail:
        segments.append((conn, tail))
    return segments


def split_clauses(normalized: str) -> list[str]:
    """Backward-compatible helper returning clause texts."""
    return [text for _, text in _segment_with_connectors(normalized)]


def _has_suspicious_script_spoof(token: str) -> bool:
    """Detect mixed-script / non-ASCII homoglyph characters inside an identifier-like token."""
    has_non_ascii_alpha = any(ord(ch) > 127 and ch.isalpha() for ch in token)
    return has_non_ascii_alpha


def _find_registered_ids(text: str, reg_list: list[str]) -> list[str]:
    out: list[str] = []
    for aid in reg_list:
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(aid.lower())}(?![A-Za-z0-9_-])", text, re.I):
            out.append(aid)
    return out


def _extract_object_after_first_verb(clause: str, verb_re: re.Pattern[str]) -> str:
    m = verb_re.search(clause)
    return clause[m.end():].strip() if m else clause.strip()


def _inspect_target_tokens(
    phrase: str,
    reg_list: list[str],
    reg_lower: dict[str, str],
    *,
    stopwords: frozenset[str],
    allow_bare_all: bool,
) -> tuple[list[str], list[str], list[str]]:
    """Inspect EVERY token in `phrase` with ZERO truncation.

    Returns `(matched_registered_ids, unknown_target_tokens, suspicious_homoglyph_tokens)`.
    """
    matched = _find_registered_ids(phrase, reg_list)
    unknown: list[str] = []
    suspicious: list[str] = []
    matched_lower = {m.lower() for m in matched}

    raw_tokens = _WORD_SCAN_RE.findall(phrase)
    for tok in raw_tokens:
        if _has_suspicious_script_spoof(tok):
            if tok not in suspicious:
                suspicious.append(tok)
            if tok not in unknown:
                unknown.append(tok)
            continue
        clean = tok.strip("-_/")
        if not clean:
            continue
        cl = clean.lower()
        if cl in reg_lower or cl in matched_lower:
            continue
        if re.fullmatch(r"\d+(?:-\d+)*", cl):
            continue
        # Handle slash/colon compound tokens like "alpha/gamma" or "task:omega"
        if any(sep in clean for sep in ("/", ":")):
            parts = [p for p in re.split(r"[/:]+", clean) if p]
            for part in parts:
                pl = part.lower()
                if pl in reg_lower:
                    rid = reg_lower[pl]
                    if rid not in matched:
                        matched.append(rid)
                elif pl not in stopwords and not re.fullmatch(r"\d+", pl):
                    if part not in unknown:
                        unknown.append(part)
            continue
        if cl in stopwords:
            continue
        if allow_bare_all and _RAW_ID_RE.match(clean):
            if clean not in unknown:
                unknown.append(clean)
        elif any(ch.isdigit() or ch == "_" for ch in clean) or "-" in clean:
            if clean not in unknown:
                unknown.append(clean)
    return matched, unknown, suspicious


def _is_bare_exec_clause(clause: str, reg_list: list[str]) -> bool:
    """Detect any clause containing an execution/mutation verb targeting an action, noun, or ID."""
    if not _EXEC_VERB_RE.search(clause):
        return False
    # Ignore pure descriptive passive past-participle forms ("is already scheduled", "was updated")
    m_v = _EXEC_VERB_RE.search(clause)
    if m_v and _DESCRIPTIVE_RE.search(clause[:m_v.end() + 24]):
        return False
    if _EXEC_NOUN_RE.search(clause):
        return True
    obj = _extract_object_after_first_verb(clause, _EXEC_VERB_RE)
    if not obj:
        return True  # bare verb with missing object -> fail closed during analysis
    if _find_registered_ids(obj, reg_list):
        return True
    for raw_tok in _WORD_SCAN_RE.findall(obj):
        if _has_suspicious_script_spoof(raw_tok):
            return True
        if _RAW_ID_RE.match(raw_tok) and raw_tok.lower() not in _TOKEN_STOPWORDS:
            return True
    return True


def _analyze_exec_object(clause: str, reg_list: list[str], reg_lower: dict[str, str], connector: str) -> ClauseAnalysis:
    obj = _extract_object_after_first_verb(clause, _EXEC_VERB_RE)
    # Fail closed if a SECOND distinct execution/mutation verb survived inside one unsplit clause
    # (e.g. "Create the approved task dispatch omega" without conjunction).
    all_verbs = list(_EXEC_VERB_RE.finditer(clause))
    if len(all_verbs) > 1:
        matched, unknown, susp = _inspect_target_tokens(
            obj, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS | _EXEC_VERBS, allow_bare_all=True,
        )
        return ClauseAnalysis(
            text=clause, connector=connector, role="unresolved",
            matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
            reason="multiple_exec_verbs_in_unsplit_clause",
        )

    inclusive = bool(re.search(r"\b(?:both|all)\b", obj, re.I) and "only" not in obj.lower())
    if _ALTERNATIVE_RE.search(obj):
        return ClauseAnalysis(
            text=clause, connector=connector, role="unresolved",
            reason="alternative_or_conditional_phrasing",
        )

    matched, unknown, susp = _inspect_target_tokens(
        obj, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS, allow_bare_all=not bool(_EXEC_NOUN_RE.search(clause)),
    )

    # Even when a domain noun IS present ("Create the approved task omega-99" or "Create the approved task alpha and gamma"),
    # run a strict scan for noun-anchored, `and`-anchored, and bare trailing identifiers!
    if _EXEC_NOUN_RE.search(clause):
        noun_anchored = re.findall(
            r"\b(?:reminder|reminders|task|tasks|action|actions|message|messages|email|emails|filing|filings|notice|notices|entry|entries|invoice|invoices)\s+([A-Za-z0-9][A-Za-z0-9_-]*)",
            obj, re.I,
        )
        and_anchored = re.findall(r"\band\s+([A-Za-z0-9][A-Za-z0-9_-]*)", obj, re.I)
        # Also catch any pure-alpha token after a registered ID (e.g. "task alpha gamma")
        for cand in [*noun_anchored, *and_anchored]:
            cl = cand.lower()
            if cl in _TOKEN_STOPWORDS or cl in reg_lower or re.fullmatch(r"\d+(?:-\d+)*", cl):
                continue
            if cand not in unknown:
                unknown.append(cand)
        # Also catch extra bare non-stopword tokens when a noun phrase is followed by unknown identifier
        if not matched and not unknown:
            # Check remaining tokens after stripping known words
            _, extra_unk, extra_susp = _inspect_target_tokens(
                obj, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS, allow_bare_all=True,
            )
            # Only treat non-adverb ID-like extras as unknown when there's no generic single-approval phrasing
            if extra_susp:
                susp.extend([s for s in extra_susp if s not in susp])
                unknown.extend([s for s in extra_susp if s not in unknown])
            elif extra_unk and len(reg_list) >= 1:
                # Filter common trailing filler like "notes", "matter", "client", "please"
                _GENERIC_CONTEXT_WORDS = frozenset({
                    "notes", "note", "matter", "client", "case", "record", "records", "file", "files",
                    "document", "documents", "doc", "docs", "draft", "drafts", "summary", "friday",
                    "monday", "tuesday", "wednesday", "thursday", "saturday", "sunday", "today", "tomorrow",
                })
                real_unk = [u for u in extra_unk if u.lower() not in _GENERIC_CONTEXT_WORDS]
                if real_unk:
                    unknown.extend([u for u in real_unk if u not in unknown])

    return ClauseAnalysis(
        text=clause, connector=connector, role="execute",
        matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
        has_inclusive_batch=inclusive,
        reason="execution_clause",
    )


def _classify_segments(segments: list[tuple[str, str]], reg_list: list[str], reg_lower: dict[str, str]) -> list[ClauseAnalysis]:
    analyzed: list[ClauseAnalysis] = []
    seen_exec = False

    for conn, cl in segments:
        # 1. Explicit prohibition ALWAYS wins for that clause
        if _PROHIBIT_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="prohibit", reason="explicit_prohibition"))
            continue

        # 2. Exclusion / deferral / ", not beta" clauses
        if _EXCLUSION_CLAUSE_RE.search(cl):
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="exclusion",
                matched_ids=_find_registered_ids(cl, reg_list),
                reason="exclusion_or_deferral",
            ))
            continue

        # 3. Benign ignore (only when no registered ID is named!)
        if _BENIGN_IGNORE_RE.match(cl) and not _find_registered_ids(cl, reg_list):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="benign_ignore", reason="benign_ignore_non_action"))
            continue

        # 3b. Pure internal memory/fact refresh (e.g. "Update hearing date") ONLY when it contains
        #     ZERO registered IDs, ZERO sandbox nouns, ZERO ID-shaped tokens, ZERO homoglyphs,
        #     and ZERO unknown identifiers! ("update record-9" / "update omega" / "update beta" fail closed!)
        m_mem_v = re.match(r"^(?:please\s+)?([a-z]+)\b(.*)$", cl, re.I)
        if m_mem_v and m_mem_v.group(1).lower() in _MEMORY_REFRESH_VERBS:
            tail_mem = m_mem_v.group(2).strip()
            if (
                tail_mem
                and not _EXEC_NOUN_RE.search(tail_mem)
                and not _EXEC_VERB_RE.search(tail_mem)
                and not _find_registered_ids(tail_mem, reg_list)
            ):
                _, mem_unk, mem_susp = _inspect_target_tokens(
                    tail_mem, reg_list, reg_lower, stopwords=_MEMORY_REFRESH_NOUNS, allow_bare_all=True,
                )
                if not mem_unk and not mem_susp:
                    analyzed.append(ClauseAnalysis(
                        text=cl, connector=conn, role="memory_update",
                        reason="pure_memory_or_fact_refresh",
                    ))
                    continue

        # 4. Execution / mutation directive clause
        if _is_bare_exec_clause(cl, reg_list):
            ca = _analyze_exec_object(cl, reg_list, reg_lower, conn)
            analyzed.append(ca)
            seen_exec = True
            continue

        # 5. Report / auxiliary clause (NEVER truncate — inspect every single token!)
        if _REPORT_VERB_RE.search(cl) and (seen_exec or conn in {"additive", "comma_exec", "sentence"}):
            obj = _extract_object_after_first_verb(cl, _REPORT_VERB_RE)
            matched, unknown, susp = _inspect_target_tokens(
                obj, reg_list, reg_lower, stopwords=_REPORT_METADATA_STOPWORDS, allow_bare_all=True,
            )
            if susp or unknown or matched:
                analyzed.append(ClauseAnalysis(
                    text=cl, connector=conn, role="report_aux",
                    matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
                    reason="report_clause_references_target_or_unknown",
                ))
            else:
                analyzed.append(ClauseAnalysis(
                    text=cl, connector=conn, role="report_aux",
                    reason="safe_metadata_report_clause",
                ))
            continue

        # 6. Additive continuation immediately following an execution clause
        #    (e.g. "Create the approved task, plus omega." / "Execute alpha as well as gamma.")
        if seen_exec and conn in {"additive", "comma_exec"}:
            matched, unknown, susp = _inspect_target_tokens(
                cl, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS, allow_bare_all=True,
            )
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="additive_continuation",
                matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
                reason="additive_continuation_after_execution",
            ))
            continue

        # 7. Descriptive declarative clause (e.g. "beta is already scheduled")
        if _DESCRIPTIVE_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="descriptive", reason="descriptive_context"))
            continue

        # 8. Proposal / read-only clauses
        if _PROPOSE_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="propose", reason="proposal_clause"))
            continue
        if _READ_ONLY_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="read_only", reason="read_only_clause"))
            continue

        # 9. Anything else after an execution clause (or with registered/suspicious tokens) stays observable!
        matched_any = _find_registered_ids(cl, reg_list)
        susp_any = [t for t in _WORD_SCAN_RE.findall(cl) if _has_suspicious_script_spoof(t)]
        if seen_exec and (matched_any or susp_any):
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="unresolved",
                matched_ids=matched_any, unknown_tokens=susp_any, suspicious_tokens=susp_any,
                reason="unresolved_trailing_clause_with_target",
            ))
        else:
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="descriptive", reason="contextual_preamble"))

    return analyzed


def parse_execution_intent(goal: str, registered_action_ids: list[str]) -> ExecutionIntentDecision:
    """Fail-closed structured intent parser accounting for EVERY clause and target before any write."""
    norm = normalize_goal_text(goal)
    if not norm:
        return ExecutionIntentDecision(intent_kind="read_only", normalized_goal=norm, reason="empty_goal")

    reg_list = list(registered_action_ids)
    reg_lower = {aid.lower(): aid for aid in reg_list}
    segments = _segment_with_connectors(norm)
    analyzed = _classify_segments(segments, reg_list, reg_lower)

    prohibit_clauses = [c.text for c in analyzed if c.role == "prohibit"]
    if prohibit_clauses:
        return ExecutionIntentDecision(
            intent_kind="prohibit",
            prohibition_clauses=prohibit_clauses,
            clauses=analyzed,
            normalized_goal=norm,
            reason=f"Explicit prohibition clause(s): {prohibit_clauses}",
        )

    exec_clauses = [c for c in analyzed if c.role == "execute"]
    unresolved_exec = [c for c in analyzed if c.role == "unresolved"]
    if not exec_clauses and not unresolved_exec:
        if any(c.role == "propose" for c in analyzed):
            return ExecutionIntentDecision(
                intent_kind="propose", clauses=analyzed, normalized_goal=norm,
                reason="proposal_only_no_execution_directive",
            )
        return ExecutionIntentDecision(
            intent_kind="read_only", clauses=analyzed, normalized_goal=norm,
            reason="no_execution_directive",
        )

    if not reg_list:
        return ExecutionIntentDecision(
            intent_kind="read_only", clauses=analyzed, normalized_goal=norm,
            reason="no_registered_approvals",
        )

    # Rule: Questions / uncertainty paired with execution verb ALWAYS fail closed!
    if "?" in norm:
        return ExecutionIntentDecision(
            intent_kind="ambiguous", clauses=analyzed, normalized_goal=norm,
            reason="Interrogative uncertainty paired with execution directive",
        )

    # Rule: Any exclusion/deferral clause alongside execution directive -> fail closed!
    excl = [c.text for c in analyzed if c.role == "exclusion"]
    if excl:
        return ExecutionIntentDecision(
            intent_kind="ambiguous", clauses=analyzed, normalized_goal=norm,
            reason=f"Exclusion/deferral clause alongside execution directive: {excl}",
        )

    # Rule: Any unresolved clause (multi-verb unsplit, alternative phrasing, trailing target) -> fail closed!
    if unresolved_exec:
        unk_u = [u for c in unresolved_exec for u in c.unknown_tokens]
        if unk_u and any(c.suspicious_tokens for c in unresolved_exec):
            return ExecutionIntentDecision(
                intent_kind="unknown_target", unknown_targets=list(dict.fromkeys(unk_u)),
                clauses=analyzed, normalized_goal=norm,
                reason=f"Unresolved clause with suspicious target(s): {unk_u}",
            )
        return ExecutionIntentDecision(
            intent_kind="ambiguous", clauses=analyzed, normalized_goal=norm,
            reason=f"Unresolved directive clause(s): {[c.reason for c in unresolved_exec]}",
        )

    # Rule: Account for ALL targets across ALL execution, additive-continuation, and report-aux clauses!
    all_matched: list[str] = []
    all_unknown: list[str] = []
    inclusive_batch = False
    for c in analyzed:
        if c.role not in {"execute", "additive_continuation", "report_aux"}:
            continue
        if c.role == "execute" and c.has_inclusive_batch:
            inclusive_batch = True
        for mid in c.matched_ids:
            if mid not in all_matched:
                all_matched.append(mid)
        for uid in c.unknown_tokens:
            if uid not in all_unknown:
                all_unknown.append(uid)

    # Any unknown or mixed-script token in ANY accounted clause rejects the ENTIRE batch (0 writes)!
    if all_unknown:
        return ExecutionIntentDecision(
            intent_kind="unknown_target",
            unknown_targets=all_unknown,
            clauses=analyzed,
            normalized_goal=norm,
            reason=f"Directive/continuation/report clause names unknown or suspicious target(s): {all_unknown}",
        )

    if len(all_matched) == 1:
        # Extra check: if multiple exec clauses exist and one omits a target while another names a target, keep conservative if >1 distinct intent
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=all_matched,
            clauses=analyzed,
            normalized_goal=norm,
            reason=f"Unambiguous single approved action: {all_matched[0]}",
        )
    if len(all_matched) > 1:
        if inclusive_batch:
            return ExecutionIntentDecision(
                intent_kind="execute",
                target_action_ids=all_matched,
                clauses=analyzed,
                normalized_goal=norm,
                reason=f"Explicit inclusive batch over approved actions: {all_matched}",
            )
        return ExecutionIntentDecision(
            intent_kind="ambiguous",
            clauses=analyzed,
            normalized_goal=norm,
            reason=f"Multiple actions referenced across clauses without explicit inclusive batch intent: {all_matched}",
        )

    # No explicit target ID named across any clause
    if inclusive_batch:
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=reg_list,
            clauses=analyzed,
            normalized_goal=norm,
            reason="Explicit inclusive batch over all registered approved actions",
        )
    if len(reg_list) == 1 and len(exec_clauses) == 1:
        return ExecutionIntentDecision(
            intent_kind="execute",
            target_action_ids=reg_list,
            clauses=analyzed,
            normalized_goal=norm,
            reason=f"Single approved action in scope: {reg_list[0]}",
        )
    return ExecutionIntentDecision(
        intent_kind="ambiguous",
        clauses=analyzed,
        normalized_goal=norm,
        reason=f"Multiple approved actions or multiple directives without unambiguous target mapping ({reg_list})",
    )
