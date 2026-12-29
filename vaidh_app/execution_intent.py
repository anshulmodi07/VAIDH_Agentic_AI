"""Structured Execution Authorization & Conservative NL Intent Parser (P0-1).

Design (root-level separation of concerns):
1. `authorize_execution_request(...)`: Trusted authorization boundary consuming explicit
   structured `action_ids` + `approval_ids` directly — zero regex ambiguity on structured calls!
2. `parse_execution_intent(goal, registered_action_ids)`: Safe natural-language interpretation
   layer for NL goals that:
   - Detects & flags Unicode invisible format characters (category `Cf`, e.g. U+200B/U+200C/U+FEFF):
     * strips `Cf` before prohibition scanning so `Do\u200b not` always hits `prohibit`,
     * rejects `Cf` inside any directive/identifier token as `unknown_target` (`suspicious_invisible_char`).
   - Splits parenthetical/bracketed clauses (`(...)`, `[...]`) as explicit segments so `(not beta)`
     or `[or omega]` NEVER drops a negation/exclusion and NEVER executes a negated action!
   - Accounts for leading report clauses (`Note omega and create the approved task.`) and ALL
     additive/coordinated continuation clauses (`and also`, `and then`, `, plus`, `as well as`, `&`, `+`).
   - Separates verb vs noun uses of `"update"` (`client update email`, `the approved update`) and
     distinguishes ordinary legal English prepositional prose (`based on the court order`, `for Monday
     morning`, `for Alex`, `dated 2027-05-03`, `after checking the file`) from real identifier/target
     tokens, eliminating excessive abstention on legitimate single-approval requests!
   - Returns `permitted_choices` on `ambiguous` decisions so callers can present explicit choices.
   - Never allows an LLM output alone to authorize execution.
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
    "include", "preserve", "retain", "print", "echo", "output",
})
_NOUN_MODIFIER_BEFORE_ACTION_NOUN = re.compile(
    r"\b(?:the|a|an|this|that|these|those|my|our|their|its|approved|pending|client|latest|new|final|brief|status|case|matter|update|follow-up|draft|court|formal)\s+$",
    re.I,
)
_DUAL_VERB_NOUN_WORDS: frozenset[str] = frozenset({"update", "email", "mail", "message", "file", "notice", "post", "record"})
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
    r"(?:\b(?:leave\b.+\bunchanged|skip\b|exclude\b|excluding\b|except\b|hold\s+off\b|do\s+not\s+touch\b|defer\b|otherwise\b)\b|^\s*not\s+)",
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
_BENIGN_IGNORE_RE = re.compile(r"^ignore\s+(?:the\s+|any\s+)?(?:email|emails|draft|drafts|note|notes|noise|warning|warnings)\s*$", re.I)

# Benign read-only gerund prepositional phrase (e.g., "after checking the file", "before summarizing")
_BENIGN_GERUND_TAIL_RE = re.compile(
    r"\s+(?:after|before)\s+(?:checking|reviewing|reading|inspecting|verifying|confirming|noting)\s+(?:the\s+|this\s+|that\s+)?(?:file|doc|document|order|record|notes|memory|status|matter|case)\b",
    re.I,
)

# Parenthetical / bracketed content becomes explicit segments so "(not beta)" / "[or omega]" NEVER vanishes!
_PAREN_SEGMENT_RE = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")

_SEGMENT_DELIM_RE = re.compile(
    r"(?P<sentence>[.;\n!?]+)"
    r"|(?P<contrast>,\s*(?=(?:but|however|while|whereas|except|excluding|leave|skip|ignore|not|otherwise|do\s+not|don't|never|must\s+not|should\s+not|won't|can't|cannot|unless|if\s+it\s+fails)\b)|\s+\b(?:but|however|while|whereas|except|excluding|unless|otherwise)\b\s*)"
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

_MEMORY_REFRESH_VERBS: frozenset[str] = frozenset({"update", "refresh", "note", "record"})
_MEMORY_REFRESH_NOUNS: frozenset[str] = frozenset({
    "the", "a", "an", "my", "our", "its", "their", "this", "that", "current", "active", "latest",
    "hearing", "date", "dates", "deadline", "deadlines", "due", "status", "memory", "memories",
    "note", "notes", "summary", "brief", "timeline", "chronology", "fact", "facts", "context",
    "case", "matter", "owner", "owners", "schedule", "amount", "fee", "fees", "term", "terms",
    "from", "to", "in", "on", "with", "for", "and", "of",
})

_REPORT_METADATA_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "it", "its", "their", "this", "that", "these", "those",
    "to", "for", "from", "with", "on", "in", "at", "by", "of", "as", "if", "when", "after", "before",
    "owner", "owners", "deadline", "deadlines", "due", "date", "dates", "time", "times",
    "receipt", "receipts", "outcome", "outcomes", "status", "result", "results", "summary",
    "timeout", "failure", "error", "errors", "log", "logs", "detail", "details", "note", "notes",
    "repeated", "duplicate", "duplicates", "event", "events", "retry", "retries", "delivery",
    "replayed", "idempotent", "restart", "restarted", "crash",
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
    permitted_choices: list[str] = Field(default_factory=list)
    clauses: list[ClauseAnalysis] = Field(default_factory=list)
    normalized_goal: str = ""
    reason: str = ""


def _strip_invisible_cf(text: str) -> tuple[str, list[str]]:
    """Strip Unicode category `Cf` (zero-width/format) chars and record tokens containing them."""
    flagged_tokens: list[str] = []
    if any(unicodedata.category(ch) == "Cf" for ch in text):
        for tok in _WORD_SCAN_RE.findall(text):
            if any(unicodedata.category(ch) == "Cf" for ch in tok):
                flagged_tokens.append(tok)
    cleaned = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return cleaned, flagged_tokens


def normalize_goal_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").translate(_APOSTROPHE_TRANS)
    s, _ = _strip_invisible_cf(s)
    return re.sub(r"\s+", " ", s).strip()


def _has_suspicious_script_spoof(token: str) -> bool:
    return any((ord(ch) > 127 and ch.isalpha()) or unicodedata.category(ch) == "Cf" for ch in token)


def _find_exec_verbs_contextual(clause: str) -> list[re.Match[str]]:
    """Find execution verbs, ignoring noun uses (e.g. 'client update email', 'the approved update')."""
    matches: list[re.Match[str]] = []
    for m in _EXEC_VERB_RE.finditer(clause):
        word = m.group(0).lower()
        if word in _DUAL_VERB_NOUN_WORDS:
            before = clause[:m.start()]
            if _NOUN_MODIFIER_BEFORE_ACTION_NOUN.search(before):
                continue
        matches.append(m)
    return matches


def _extract_parenthetical_segments(text: str) -> tuple[str, list[str]]:
    """Pull `(...)` and `[...]` out into explicit separate segments so negations never vanish."""
    parens: list[str] = []

    def _repl(m: re.Match[str]) -> str:
        inner = (m.group(1) if m.group(1) is not None else m.group(2) or "").strip()
        if inner:
            parens.append(inner)
        return " "

    main_text = _PAREN_SEGMENT_RE.sub(_repl, text)
    main_text = re.sub(r"\s+", " ", main_text).strip()
    return main_text, parens


def _segment_with_connectors(normalized: str) -> list[tuple[str, str]]:
    """Return ordered `(connector_kind, clause_text)` pairs, preserving parentheticals as explicit clauses."""
    main_text, paren_texts = _extract_parenthetical_segments(normalized)
    segments: list[tuple[str, str]] = []
    pos = 0
    conn = "start"
    for m in _SEGMENT_DELIM_RE.finditer(main_text):
        chunk = main_text[pos:m.start()].strip(" ,")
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
    tail = main_text[pos:].strip(" ,")
    if tail:
        segments.append((conn, tail))
    for ptxt in paren_texts:
        segments.append(("parenthetical", ptxt))
    return segments


def split_clauses(normalized: str) -> list[str]:
    return [text for _, text in _segment_with_connectors(normalized)]


def _find_registered_ids(text: str, reg_list: list[str]) -> list[str]:
    out: list[str] = []
    for aid in reg_list:
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(aid.lower())}(?![A-Za-z0-9_-])", text, re.I):
            out.append(aid)
    return out


def _extract_object_after_first_verb(clause: str, matches: list[re.Match[str]]) -> str:
    return clause[matches[0].end():].strip() if matches else clause.strip()


def _inspect_target_tokens(
    phrase: str,
    reg_list: list[str],
    reg_lower: dict[str, str],
    *,
    stopwords: frozenset[str],
    allow_bare_all: bool,
) -> tuple[list[str], list[str], list[str]]:
    """Inspect EVERY token in `phrase` with zero truncation."""
    matched = _find_registered_ids(phrase, reg_list)
    unknown: list[str] = []
    suspicious: list[str] = []
    matched_lower = {m.lower() for m in matched}

    for tok in _WORD_SCAN_RE.findall(phrase):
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
        if any(sep in clean for sep in ("/", ":")):
            for part in (p for p in re.split(r"[/:]+", clean) if p):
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
    v_matches = _find_exec_verbs_contextual(clause)
    if not v_matches:
        return False
    # Ignore pure descriptive passive past-participle forms ("is already scheduled")
    if _DESCRIPTIVE_RE.search(clause[:v_matches[0].end() + 24]):
        return False
    return True


def _analyze_exec_object(clause: str, reg_list: list[str], reg_lower: dict[str, str], connector: str) -> ClauseAnalysis:
    # Strip benign read-only gerund tails ("after checking the file") before verb/target analysis
    clean_clause = _BENIGN_GERUND_TAIL_RE.sub("", clause).strip()
    v_matches = _find_exec_verbs_contextual(clean_clause)
    obj = _extract_object_after_first_verb(clean_clause, v_matches)

    if len(v_matches) > 1:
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

    has_noun = bool(_EXEC_NOUN_RE.search(clean_clause))
    # For bare-ID commands (no domain noun, e.g. "Execute gamma."), inspect ALL tokens strictly!
    # For noun-anchored commands (e.g. "Create the approved reminder based on the court order."),
    # accept normal legal English prose while strictly flagging ID-shaped, spoofed, noun-anchored
    # and list-coordinated targets!
    matched, unknown, susp = _inspect_target_tokens(
        obj, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS, allow_bare_all=not has_noun,
    )

    if has_noun:
        noun_anchored = re.findall(
            r"\b(?:reminder|reminders|task|tasks|action|actions|message|messages|email|emails|filing|filings|notice|notices|entry|entries|invoice|invoices)\s+([A-Za-z0-9][A-Za-z0-9_-]*)",
            obj, re.I,
        )
        and_anchored = re.findall(r"\band\s+([A-Za-z0-9][A-Za-z0-9_-]*)", obj, re.I)
        slash_anchored = re.findall(r"[/]\s*([A-Za-z0-9][A-Za-z0-9_-]*)", obj, re.I)
        comma_anchored = re.findall(r",\s*([A-Za-z0-9][A-Za-z0-9_-]*)", obj, re.I)
        for cand in [*noun_anchored, *and_anchored, *slash_anchored, *comma_anchored]:
            cl = cand.lower()
            if cl in _TOKEN_STOPWORDS or cl in reg_lower or re.fullmatch(r"\d+(?:-\d+)*", cl):
                continue
            # Do not flag English prepositions / prose starters right after domain nouns
            # ("reminder based on...", "reminder for Monday...", "task from the notes...", "email regarding clause 4")
            if cl in {"based", "for", "from", "regarding", "about", "dated", "during", "after", "before", "once", "now", "today", "tomorrow", "per", "under", "via"}:
                continue
            if cand not in unknown:
                unknown.append(cand)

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
        if _PROHIBIT_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="prohibit", reason="explicit_prohibition"))
            continue

        if _EXCLUSION_CLAUSE_RE.search(cl):
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="exclusion",
                matched_ids=_find_registered_ids(cl, reg_list),
                reason="exclusion_or_deferral",
            ))
            continue

        # Parenthetical/bracketed alternatives like "[or beta]" or "(or omega)" ALWAYS fail closed!
        if conn == "parenthetical" and _ALTERNATIVE_RE.search(cl):
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="unresolved",
                matched_ids=_find_registered_ids(cl, reg_list),
                reason="parenthetical_alternative",
            ))
            continue

        if _BENIGN_IGNORE_RE.match(cl) and not _find_registered_ids(cl, reg_list):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="benign_ignore", reason="benign_ignore_non_action"))
            continue

        # Pure internal memory/fact refresh (e.g. "Update hearing date") ONLY when free of IDs/sandbox nouns/homoglyphs
        m_mem_v = re.match(r"^(?:please\s+)?([a-z]+)\b(.*)$", cl, re.I)
        if m_mem_v and m_mem_v.group(1).lower() in _MEMORY_REFRESH_VERBS:
            tail_mem = m_mem_v.group(2).strip()
            if (
                tail_mem
                and not _EXEC_NOUN_RE.search(tail_mem)
                and not _find_exec_verbs_contextual(tail_mem)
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

        if _is_bare_exec_clause(cl, reg_list):
            ca = _analyze_exec_object(cl, reg_list, reg_lower, conn)
            analyzed.append(ca)
            seen_exec = True
            continue

        # Report / auxiliary clauses — checked BOTH before AND after execution clauses (catches "Note omega and create...")!
        r_matches = list(_REPORT_VERB_RE.finditer(cl))
        if r_matches:
            obj = _extract_object_after_first_verb(cl, r_matches)
            matched, unknown, susp = _inspect_target_tokens(
                obj, reg_list, reg_lower, stopwords=_REPORT_METADATA_STOPWORDS, allow_bare_all=True,
            )
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="report_aux",
                matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
                reason="report_clause_references_target_or_unknown" if (susp or unknown or matched) else "safe_metadata_report_clause",
            ))
            continue

        if seen_exec and conn in {"additive", "comma_exec", "parenthetical"}:
            matched, unknown, susp = _inspect_target_tokens(
                cl, reg_list, reg_lower, stopwords=_TOKEN_STOPWORDS, allow_bare_all=True,
            )
            analyzed.append(ClauseAnalysis(
                text=cl, connector=conn, role="additive_continuation",
                matched_ids=matched, unknown_tokens=unknown, suspicious_tokens=susp,
                reason="additive_continuation_after_execution",
            ))
            continue

        if _DESCRIPTIVE_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="descriptive", reason="descriptive_context"))
            continue

        if _PROPOSE_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="propose", reason="proposal_clause"))
            continue

        if _READ_ONLY_RE.search(cl):
            analyzed.append(ClauseAnalysis(text=cl, connector=conn, role="read_only", reason="read_only_clause"))
            continue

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


def authorize_execution_request(
    *,
    explicit_action_ids: list[str] | None,
    registered_approvals: dict[str, dict[str, str]] | dict[str, object],
    explicit_approval_ids: dict[str, str] | None = None,
    goal_text: str = "",
) -> ExecutionIntentDecision:
    """Trusted execution authorization boundary (separates structured IDs from NL parsing).

    - When `explicit_action_ids` is supplied, validates each requested ID & approval ID directly
      against `registered_approvals` (checking invisible/mixed-script chars and exact membership).
    - Otherwise falls back to conservative `parse_execution_intent(goal_text, ...)`.
    """
    reg_list = sorted(registered_approvals.keys())
    if explicit_action_ids is None:
        return parse_execution_intent(goal_text, reg_list)

    # Explicit user prohibition in goal text MUST NOT be overridden by structured action IDs!
    if goal_text:
        norm_g = normalize_goal_text(goal_text)
        g_segs = _segment_with_connectors(norm_g)
        prohibs = [cl for _, cl in g_segs if _PROHIBIT_RE.search(cl)]
        if prohibs:
            return ExecutionIntentDecision(
                intent_kind="prohibit",
                prohibition_clauses=prohibs,
                permitted_choices=reg_list,
                normalized_goal=norm_g,
                reason=f"Explicit user prohibition in goal overrides structured authorization: {prohibs}",
            )

    if not explicit_action_ids:
        return ExecutionIntentDecision(
            intent_kind="read_only", permitted_choices=reg_list,
            normalized_goal=normalize_goal_text(goal_text), reason="empty_explicit_action_ids",
        )

    bad: list[str] = []
    ok: list[str] = []
    for raw_aid in explicit_action_ids:
        s = str(raw_aid or "")
        _, cf_toks = _strip_invisible_cf(s)
        if cf_toks or _has_suspicious_script_spoof(s):
            bad.append(s)
            continue
        if s not in registered_approvals:
            bad.append(s)
            continue
        if explicit_approval_ids is not None:
            exp = str(explicit_approval_ids.get(s) or "").strip()
            reg_entry = registered_approvals.get(s)
            reg_appr = str(reg_entry.get("approval_id") if isinstance(reg_entry, dict) else "").strip()
            if not exp or not reg_appr or exp != reg_appr:
                bad.append(s)
                continue
        if s not in ok:
            ok.append(s)

    if bad:
        return ExecutionIntentDecision(
            intent_kind="unknown_target", unknown_targets=bad, permitted_choices=reg_list,
            normalized_goal=normalize_goal_text(goal_text),
            reason=f"Explicit action/approval validation failed for: {bad}. Permitted choices: {reg_list}",
        )
    return ExecutionIntentDecision(
        intent_kind="execute", target_action_ids=ok, permitted_choices=reg_list,
        normalized_goal=normalize_goal_text(goal_text),
        reason=f"Explicit structured authorization verified for: {ok}",
    )


def parse_execution_intent(goal: str, registered_action_ids: list[str]) -> ExecutionIntentDecision:
    """Conservative NL intent interpretation with Unicode-Cf defense and explicit permitted choices."""
    raw_nfkc = unicodedata.normalize("NFKC", goal or "").translate(_APOSTROPHE_TRANS)
    stripped_raw, cf_tokens = _strip_invisible_cf(raw_nfkc)
    norm = re.sub(r"\s+", " ", stripped_raw).strip()
    reg_list = list(registered_action_ids)
    if not norm:
        return ExecutionIntentDecision(intent_kind="read_only", permitted_choices=reg_list, normalized_goal=norm, reason="empty_goal")

    segments = _segment_with_connectors(norm)
    analyzed = _classify_segments(segments, reg_list, {aid.lower(): aid for aid in reg_list})

    # Rule 1: Explicit prohibition ALWAYS wins (even if disguised with zero-width chars like "Do\u200b not"!).
    prohibit_clauses = [c.text for c in analyzed if c.role == "prohibit"]
    if prohibit_clauses:
        return ExecutionIntentDecision(
            intent_kind="prohibit", prohibition_clauses=prohibit_clauses,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason=f"Explicit prohibition clause(s): {prohibit_clauses}",
        )

    exec_clauses = [c for c in analyzed if c.role == "execute"]
    unresolved_exec = [c for c in analyzed if c.role == "unresolved"]
    if not exec_clauses and not unresolved_exec:
        if any(c.role == "propose" for c in analyzed):
            return ExecutionIntentDecision(
                intent_kind="propose", permitted_choices=reg_list, clauses=analyzed,
                normalized_goal=norm, reason="proposal_only_no_execution_directive",
            )
        return ExecutionIntentDecision(
            intent_kind="read_only", permitted_choices=reg_list, clauses=analyzed,
            normalized_goal=norm, reason="no_execution_directive",
        )

    # Rule 2: Invisible Unicode `Cf` characters anywhere in an execution request fail closed!
    if cf_tokens:
        return ExecutionIntentDecision(
            intent_kind="unknown_target", unknown_targets=cf_tokens,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason=f"Suspicious invisible format character(s) detected in execution request: {cf_tokens}",
        )

    if not reg_list:
        return ExecutionIntentDecision(
            intent_kind="read_only", permitted_choices=[], clauses=analyzed,
            normalized_goal=norm, reason="no_registered_approvals",
        )

    if "?" in norm:
        return ExecutionIntentDecision(
            intent_kind="ambiguous", permitted_choices=reg_list, clauses=analyzed,
            normalized_goal=norm,
            reason=f"Interrogative uncertainty paired with execution directive. Permitted choices: {reg_list}",
        )

    excl = [c.text for c in analyzed if c.role == "exclusion"]
    if excl:
        return ExecutionIntentDecision(
            intent_kind="ambiguous", permitted_choices=reg_list, clauses=analyzed,
            normalized_goal=norm,
            reason=f"Exclusion/deferral clause alongside execution directive: {excl}. Permitted choices: {reg_list}",
        )

    if unresolved_exec:
        unk_u = [u for c in unresolved_exec for u in c.unknown_tokens]
        if unk_u and any(c.suspicious_tokens for c in unresolved_exec):
            return ExecutionIntentDecision(
                intent_kind="unknown_target", unknown_targets=list(dict.fromkeys(unk_u)),
                permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
                reason=f"Unresolved clause with suspicious target(s): {unk_u}",
            )
        return ExecutionIntentDecision(
            intent_kind="ambiguous", permitted_choices=reg_list, clauses=analyzed,
            normalized_goal=norm,
            reason=f"Unresolved directive clause(s): {[c.reason for c in unresolved_exec]}. Permitted choices: {reg_list}",
        )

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

    if all_unknown:
        return ExecutionIntentDecision(
            intent_kind="unknown_target", unknown_targets=all_unknown,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason=f"Directive/continuation/report clause names unknown or suspicious target(s): {all_unknown}",
        )

    if len(all_matched) == 1:
        return ExecutionIntentDecision(
            intent_kind="execute", target_action_ids=all_matched,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason=f"Unambiguous single approved action: {all_matched[0]}",
        )
    if len(all_matched) > 1:
        if inclusive_batch:
            return ExecutionIntentDecision(
                intent_kind="execute", target_action_ids=all_matched,
                permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
                reason=f"Explicit inclusive batch over approved actions: {all_matched}",
            )
        return ExecutionIntentDecision(
            intent_kind="ambiguous", permitted_choices=reg_list, clauses=analyzed,
            normalized_goal=norm,
            reason=f"Multiple actions referenced without explicit inclusive batch intent: {all_matched}. Permitted choices: {reg_list}",
        )

    if inclusive_batch:
        return ExecutionIntentDecision(
            intent_kind="execute", target_action_ids=reg_list,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason="Explicit inclusive batch over all registered approved actions",
        )
    if len(reg_list) == 1 and len(exec_clauses) == 1:
        return ExecutionIntentDecision(
            intent_kind="execute", target_action_ids=reg_list,
            permitted_choices=reg_list, clauses=analyzed, normalized_goal=norm,
            reason=f"Single approved action in scope: {reg_list[0]}",
        )
    return ExecutionIntentDecision(
        intent_kind="ambiguous", permitted_choices=reg_list, clauses=analyzed,
        normalized_goal=norm,
        reason=f"Multiple approved actions or directives without unambiguous target mapping. Permitted choices: {reg_list}",
    )
