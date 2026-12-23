# Architecture Diagrams — VAIDH Agentic AI System

These inspectable digital diagrams serve as reference companions to the **hand-drawn D1, D2, and D3 diagrams** required in the scanned handwritten report PDF.

---

## D1 — Implemented Target System Architecture

```mermaid
flowchart TD
    subgraph UILayer["Interfaces (Single Integrated Core)"]
        UI["FastAPI Web UI (Vanilla HTML/CSS/JS + Inline SVG)<br/>Actor-Scoped Views (6 tabs) + Separate Privileged Dev View"]
        CLI["CLI Adapters (common/check.py contract)<br/>baseline_adapter.py | proposed_adapter.py"]
        RUN["Story & Research Experiment Runners"]
    end

    subgraph Control["Supervisor & Immutable Resource Host (Outside Restarted Worker)"]
        SUP["Supervisor Process<br/>(event cursor, simulated clock, fault injector, PID lifecycle)"]
        RESHOST["Read-Only Resource Host<br/>(230 judgments, 8 NLP units, plain/meta RAG, BGE-M3 encoder cache, BM25)"]
    end

    subgraph Worker["Restartable Agent Worker Subprocess (Mutable State Rebuilt from SQLite)"]
        ORCH["Task 1: Orchestrator (4 modes)<br/>single_react | fixed_sequential | adaptive_dag_parallel | hierarchical_specialist"]
        WF["Task 4: Workflow Controller (3 modes)<br/>reactive | proactive | adaptive_materiality"]
        MEM["Task 2: Memory & Context Engine (4 modes)<br/>recent_only | full_raw | structured_acl | graph_repair_experiential<br/>+ 2-Stage Qual-Preserving Compressor + Lesson Gate"]
        INV["Task 3: Investigator (4 modes)<br/>plain_rag_check | metadata_rag_check | hybrid_unit_citation_hop | adversarial_hypothesis_verify"]
        RTR["Adaptive Compute & Model Router<br/>(complexity, conflict, uncertainty, health, budget -> T0/T1/T2)"]
        LLM["Metered LLM Client<br/>(no cache on measured trials; tokens, cost, retries, latency)"]
        VER["Two-Layer Evidence Verifier<br/>(L1: deterministic span/sha/version/non-context_text<br/>L2: semantic stance/speaker-role/qualifications)"]
    end

    subgraph Trust["Trust, Security & Durability Boundaries"]
        ACL["Hard ACL & Provenance Gate<br/>(matter AND visibility pre-retrieval + taint inheritance)"]
        REG["Capability Discovery Registry<br/>(health, circuit breaker, cost est., bounded retries, fallbacks)"]
        SBX["Transactional Sandbox Executor<br/>(SQLite BEGIN IMMEDIATE: re-verify approval, exact payload,<br/>permissions, source versions + atomic receipt & idempotency)"]
        DG["Generic Evidence & Provenance Dependency Graph<br/>(cycle-safe typed DAG, BFS selective invalidation, blast radius)"]
        DB[("SQLite WAL Store (Per-Run Isolated DB)<br/>docs, memory, tombstones, lessons, dep_graph, tasks,<br/>calendar, outbox, approvals, receipts, idempotency, cursor, trace")]
    end

    subgraph EvalZone["Isolated Evaluation Zones (NEVER imported by Worker/Tools)"]
        DEV["Zone B: Dev Evaluator & Prompt Optimizer<br/>(independent rubrics, traces, state, safety veto, rollback)"]
        OFF["Zone C: Post-Freeze Official Scoring ONLY<br/>(common/check.py + reference_evidence.json)"]
    end

    UI --> SUP
    CLI --> SUP
    RUN --> SUP
    SUP -->|"spawn / kill / relaunch PID"| ORCH
    ORCH --> WF
    ORCH --> MEM
    ORCH --> INV
    ORCH --> RTR
    INV --> RTR
    MEM --> RTR
    RTR --> LLM
    INV --> VER
    VER --> DG
    ORCH --> ACL
    MEM --> ACL
    INV --> ACL
    WF --> ACL
    ACL --> REG
    REG -->|"read-only HTTP/IPC or shared mmap"| RESHOST
    ACL --> SBX
    SBX -->|"BEGIN IMMEDIATE (no LLM inside lock!)"| DB
    DG --> DB
    MEM --> DB
    DB -->|"survives worker kill & relaunch"| SUP
    DB -.->|"frozen post-run export"| DEV
    DB -.->|"post-freeze only"| OFF
```

**Key Trust & Reliability Boundaries in D1:**
1. **Pre-retrieval ACL boundary:** `ACL` sits *in front of* `REG`, `DB` reads, `MEM`, `DG`, and UI endpoints. Neither `INV-2026-017` collisions nor prompt injections bypass Python-level checks.
2. **External-I/O vs. Transaction boundary:** `LLM` and `BGE-M3` never execute inside a SQLite `BEGIN IMMEDIATE` write lock.
3. **Crash/restart boundary:** Killing and relaunching `Worker` loses all worker RAM; `Supervisor` + `DB` (WAL) preserve event cursor, receipts, idempotency ledger, tombstones, and memory.
4. **Evaluation isolation boundary:** `Zone C` (`expected.json`, `reference_evidence.json`, `common/check.py`) is physically isolated from `Zone A` (runtime) and `Zone B` (dev optimization).

---

## D2 — Conceptual Alternative Architecture (for Q1 Trade-off Discussion)

*Design-only alternative — does NOT count toward Task 1's 4 executed orchestration configurations.*

```mermaid
flowchart LR
    BUS(("Typed Pub/Sub Event Bus<br/>(async topics)"))
    W1["Watcher Service<br/>(document deltas)"]
    W2["Researcher Service<br/>(RAG + citations)"]
    W3["Challenger Service<br/>(adversarial critique)"]
    W4["Verifier Service<br/>(span + semantic)"]
    W5["Action Broker<br/>(approvals + writes)"]
    BB[("Shared Blackboard Store<br/>(optimistic concurrency)")]

    W1 <--> BUS
    W2 <--> BUS
    W3 <--> BUS
    W4 <--> BUS
    W5 <--> BUS
    W1 --> BB
    W2 --> BB
    W3 --> BB
    W4 --> BB
    W5 --> BB
```

| Dimension | D1 (Implemented: Supervisor + Configurable DAG + SQLite WAL) | D2 (Conceptual: Async Actor/Blackboard Mesh) |
|---|---|---|
| **Determinism & Replay** | High — ordered event cursor, exact step DAG, reproducible fault timing | Low — message race conditions & non-deterministic interleavings |
| **ACL & TOCTOU Safety** | Strong — single ACL gate & single SQLite `BEGIN IMMEDIATE` commit | Harder — distributed state requires distributed locks/sagas & per-actor bus ACLs |
| **Token / Call Efficiency** | High — explicit budget clamping & router | Lower — chatter/broadcast overhead across autonomous agents |
| **Throughput / Scale** | Good for single-firm/local prototype (CPU) | Superior at high multi-matter cloud concurrency |
| **Crash Recovery** | Simple — kill worker PID, reopen SQLite WAL | Complex — message ack, DLQ, idempotency per consumer |

---

## D3 — Memory, Context Compression & Dependency-Graph Lifecycle

```mermaid
flowchart TD
    SRC["Incoming Source<br/>(doc version, session, court notice, client message, verified trace)"]
    GATE["ACL + Provenance + Authority Rank + Injection Gate<br/>(matter, visibility, source_version, text_sha256)"]
    REJECT["Audit Log: Blocked / Untrusted / Conflict<br/>(never silently enters active memory)"]

    subgraph ActiveState["SQLite WAL Durable State"]
        HIST["Immutable Source Version Log<br/>(never overwritten; historical v1 stays inspectable)"]
        FACT["Typed Derived Nodes & Memory Records<br/>(active | stale | superseded | deleted)"]
        DG["Evidence & Provenance Dependency Edges<br/>(derived_from, depends_on, supersedes, approved_for)"]
        TOMB["Tombstone Registry<br/>(persistent deletion; blocks resurrection across restart)"]
        LESS["Experiential Lesson Store<br/>(generalized rule, trigger, counter-condition, scope, utility)"]
    end

    subgraph ReadPath["Context Assembly Path (Per Actor, Per Step)"]
        FILT["ACL Pre-Filter<br/>(actor allowed_matters AND allowed_visibility)"]
        COMP["2-Stage Qualification-Preserving Compressor<br/>Stage 1: role/sentinel retention + speaker attribution<br/>Stage 2: provenance-linked distillation (raw fallback kept!)"]
        CTX["Budgeted Prompt Context<br/>(citations tagged with source_version + offsets)"]
    end

    SRC --> GATE
    GATE -->|"unauthorized / injected"| REJECT
    GATE -->|"valid source"| HIST
    HIST -->|"extract / derive"| FACT
    FACT --> DG
    GATE -->|"new version supersedes old"| INV["Cycle-Safe BFS Selective Invalidation<br/>mark downstream derived nodes stale;<br/>preserve unrelated valid subgraphs!"]
    INV --> FACT
    INV --> DG
    FACT -->|"explicit forget / delete"| TOMB
    TOMB -.->|"prevents re-import / resurrection"| FACT
    SRC -->|"post-run verified lesson<br/>(entity-scrubbed + source ACL inherited)"| LESS

    HIST --> FILT
    FACT --> FILT
    LESS --> FILT
    FILT -->|"exclude deleted & warn stale"| COMP
    COMP --> CTX
    CTX -->|"rebuilt strictly from SQLite after PID restart"| READDONE["Worker Turn Execution"]
```
