# Task: Implement an Agent Integration Rollback Manager

**Category:** coordination

## Description

Build a coordination tool that can safely roll back an agent’s tool/integration configuration to a known-good state when downstream integration checks (contracts, sandbox replay, ledger diff) fail. It should maintain a lightweight “integration snapshot” registry (tool versions, contract hashes, routing settings) and expose commands/APIs to:
- capture_snapshot(agent_id, integration_profile)
- validate_current(agent_id) (runs the existing integration-contract sampler + safe data contract checks and/or sandbox replay)
- rollback_to(agent_id, snapshot_id)
- mark_snapshot_good(agent_id, snapshot_id)

Why this is needed: the farm already has many integration validation/replay pieces, but there’s no operational mechanism to automatically return the system to a known-good configuration. This is especially important when agent updates introduce subtle contract mismatches.

Acceptance criteria:
1) Deterministic snapshotting: a snapshot must include tool identifiers + contract/data-contract hashe

## Relevant Existing Artifacts (import/extend if useful)

## Relevant existing artifacts (check before building):
  - **implement-an-agent-fallback-decision-pol** [has tests] (similarity 59%)
    A small library+CLI that determines what an agent should do when its primary tool (or integration) is unavailable, slow, or contract-invalid. It conve
  - **create-an-ai-agent-tool-call-ledger-for** (similarity 56%)
    An append-only, tamper-evident ledger for recording and auditing agent tool calls. This tool provides a durable, queryable data substrate for integrit
  - **implement-an-agent-tool-availability-fal** [has tests] (similarity 55%)
    A coordination tool that routes agent tool calls to available tools with validated fallbacks. Given an agent's current tool registry state plus a plan
  - **create-a-tool-call-sandbox-replayer-for** [has tests] (similarity 53%)
    **Hermetic replay for agent-to-tool integration contract regression testing.**
  - **implement-an-agent-integration-runbook-r** (similarity 53%)
    A coordination utility that routes failed/low-confidence agent runs to the most appropriate runbook and QA checkpointer workflow, using existing failu

## Related completed tasks:
  - Improve: Build an Agent Representation Broker to  — Add port configuration documentation to 
  - Bug: Build an Agent Representation Broker to  — Port conflicts when multiple instances t
  - Improve: Build an integrity verifier for agent da — Add more detailed error messages when fi
