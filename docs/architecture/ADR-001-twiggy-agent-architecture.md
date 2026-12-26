# ADR-001: Twiggy Genie agent architecture

- Status: accepted by the project owner as the direction for this and later milestones
- Date: 27 December 2026
- Base commit: `677611ddd8548bc064dca442a887e0fa632445d8`
- Inputs: the problem statement, the architecture research report, two independent open-source reuse reports, the Stage 0
  review, remediation and closure reports, and the source itself

## Context

The commerce backend (`app/services/`, `app/rules.py`, `app/db.py`) is transactionally sound. The defects found so far
are in the conversational layer (`app/genie/`): several text readers disagree with each other and with the model, and the
model's cart edits were once committed one tool call at a time. Two independent reuse studies found no framework that
removes a safety-critical part of this system.

## Decisions

### 1. Keep the existing infrastructure

FastAPI, Pydantic, SQLite with the existing transactional services, the official MCP Python SDK (`mcp==1.30.0`), the
existing provider adapters, the existing Claude CLI integration, and the existing frontend and bonus features.

### 2. No new runtime framework

LangGraph, the PydanticAI agent loop, the OpenAI Agents SDK, Instructor, Rasa Pro/CALM, a workflow engine and an FSM
package are not adopted. No new mandatory runtime dependency is added.

### 3. The transactional backend is authoritative

`app/services/cart.py`, `app/services/orders.py`, `app/rules.py` and `app/db.py` are the only authority on business and
transaction rules. The model is never responsible for enforcing a database, allergy, budget, confirmation or order
invariant. Anything a model proposes is validated and applied by this layer, inside a database transaction.

### 4. One cart-mutation contract for every caller

Compound cart changes go through one MCP tool, `apply_cart_changes`, whose handler applies the whole batch or nothing.
Genie and external MCP clients use the same registered tool and the same handler. Genie additionally holds a turn's
changes in memory until the planner has finished, so that one user message is one batch. No database transaction is held
open while waiting for a model.

The server cannot know that two separate requests from an external client belong to one instruction. Each call is
atomic; a sequence of calls is not.

### 5. Agreed future stages

These are design decisions. They are **not** permission to implement them without a separate task.

| Stage | Content |
|---|---|
| 1 | Pydantic `IntentFrame` extraction over the existing model transports, shadow-only at first |
| 2 | A pure, deterministic state machine backed by SQLite row versioning |
| 3 | Plain Python response dictionaries and lightweight SQLite tracing |
| 4 | Removal of legacy parsing, MCP hardening, provider parity, optional OAuth |

## Consequences

- Until Stage 1, restrictions, consent and several cart guards are still read by regular expressions. Fixes to them are
  local and tested by paraphrase, and will be superseded.
- A batch that fails leaves the cart as it was, even when part of it was valid. The user is told which part failed and
  decides. This costs some task completions and is accepted.
- `apply_cart_changes` is an addition. The eight required tool names and their schemas do not change.
