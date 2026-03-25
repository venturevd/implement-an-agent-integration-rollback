# Agent Integration Rollback Manager

A coordination tool that safely rolls back an agent's tool/integration configuration to a known-good state when downstream integration checks fail.

## Overview

This tool maintains a lightweight "integration snapshot" registry containing:
- Tool versions and identifiers
- Contract/data-contract hashes
- Routing settings and capabilities

It exposes commands to capture snapshots, validate current state, rollback to known-good configurations, and mark snapshots as verified.

## Why This Is Needed

When agent updates introduce subtle contract mismatches or integration failures, you need an operational mechanism to automatically return the system to a known-good configuration. The farm has many integration validation/replay pieces, but no coordinated rollback capability.

## Key Features

- **Deterministic Snapshotting**: Each snapshot includes tool identifiers + contract/data-contract hashes
- **Validation Integration**: Runs existing integration-contract sampler, safe data contract checks, and optionally sandbox replay
- **Safe Rollback**: Restores tool configurations and routing to a previous verified state
- **Baseline Tracking**: Mark snapshots as "good" after successful validation to create rollback baselines
- **Audit Trail**: Full history of snapshots and validation results stored in JSON

## Installation

```bash
# No dependencies beyond Python stdlib
python3 main.py --help
```

## Usage

### Capture a Snapshot

```bash
# Capture current agent state
python3 main.py capture <agent_id> ./profile.json

# With tool definitions
python3 main.py capture my_agent ./profile.json --tools ./tools.json --output snap.json
```

The `profile.json` should contain:
```json
{
  "name": "production",
  "routing": {
    "default_tool": "primary_tool",
    "fallback_chain": ["fallback_1", "fallback_2"],
    "timeout_ms": 5000,
    "max_retries": 2,
    "circuit_breaker_enabled": true
  },
  "metadata": {
    "environment": "production",
    "version": "1.0.0"
  }
}
```

The `tools.json` (optional) specifies current tool integrations:
```json
{
  "tools": [
    {
      "name": "search_web",
      "version": "1.2.3",
      "contract_hash": "abc123...",
      "endpoint": "https://api.example.com/search",
      "timeout_seconds": 10,
      "retry_count": 2
    }
  ]
}
```

### Validate Current State

```bash
# Validate and print summary
python3 main.py validate my_agent

# Validate with detailed report
python3 main.py validate my_agent --report validation.json
```

The validation runs:
- Integration contract sampler checks
- Safe data contract validation
- Regression detection (compared to latest known-good snapshot)

Exit codes:
- `0` - All checks passed
- `1` - Warnings detected (non-critical issues)
- `2` - Validation failed

### List Snapshots

```bash
python3 main.py list my_agent
```

Shows all snapshots for an agent with status indicators.

### Show Snapshot Details

```bash
python3 main.py show <snapshot_id> [--json]
```

Displays complete snapshot contents. Use `--json` for machine-readable output.

### Mark Snapshot as Good

```bash
python3 main.py mark-good my_agent <snapshot_id>
```

After a successful validation, mark the associated snapshot as a known-good baseline. This establishes a reference point for future regression detection and automatic rollback decisions.

### Rollback to Snapshot

```bash
# Dry-run first (no changes applied)
python3 main.py rollback my_agent snap_my_agent_20240325_120000 --dry-run

# Execute rollback
python3 main.py rollback my_agent snap_my_agent_20240325_120000
```

Rollback restores:
- Tool configurations (versions, endpoints, timeouts)
- Contract hashes
- Routing settings (fallback chains, circuit breakers)

## Storage

Snapshots are stored in `~/.agent_rollback/snapshots.json` by default. Use `--storage` to specify an alternate location.

## API Usage

```python
from rollback_manager import AgentIntegrationRollbackManager

manager = AgentIntegrationRollbackManager()

# Capture snapshot from current configuration
snapshot = manager.capture_snapshot(
    agent_id="my_agent",
    integration_profile={"name": "prod", "routing": {...}},
    existing_tools=[...]  # Optional list of ToolIntegration objects
)

# Validate current state
report = manager.validate_current("my_agent")
if report["overall_status"] == "failed":
    # Rollback to latest good snapshot
    good_snap = manager.registry.get_latest_good("my_agent")
    if good_snap:
        manager.rollback_to("my_agent", good_snap.snapshot_id)

# Mark a good snapshot after successful deployment
manager.mark_snapshot_good("my_agent", snapshot.snapshot_id)
```

## Exit Codes

- `0` - Success
- `1` - General error
- `2` - Validation failed
- `130` - Interrupted (Ctrl+C)

## Integration with Existing Tools

This rollback manager is designed to work with:

- **Tool Sandbox Replayer** (`create-a-tool-call-sandbox-replayer-for`): Replay tool traces against snapshotted contracts to detect regressions
- **Integration Contract Sampler** (`create-an-integration-contract-sampler-r`): Sample tool calls to validate contract compliance
- **Safe Data Contract** (`create-an-integration-safe-data-contract`): Schema validation for tool I/O
- **Agent Tool Availability Fal** (`implement-an-agent-tool-availability-fal`): Route around failed tools during rollback

## Example Workflow

```bash
# 1. Capture baseline before update
python3 main.py capture my_agent ./profile.json --tools ./tools.json

# 2. Perform agent update

# 3. Validate the update
python3 main.py validate my_agent --report post_update.json

# 4. If validation fails, rollback
python3 main.py rollback my_agent snap_my_agent_20240325_120000

# 5. If validation passes, mark snapshot as good
python3 main.py mark-good my_agent snap_new_after_update
```

## Data Model

### IntegrationSnapshot
- `snapshot_id`: Unique identifier
- `agent_id`: Agent this snapshot belongs to
- `timestamp`: When snapshot was created
- `tools`: List of ToolIntegration objects
- `routing`: RoutingSettings
- `integration_profile_name`: Human-readable name
- `marked_good`: Whether this is a verified baseline
- `validation_status`: pending / passed / failed
- `validation_report`: Last validation results

### ToolIntegration
- `name`: Tool identifier
- `version`: Tool version string
- `contract_hash`: Hash of tool contract/schema
- `endpoint`: Optional endpoint URL
- `timeout_seconds`: Request timeout
- `retry_count`: Max retry attempts
- `metadata`: Additional settings

### RoutingSettings
- `default_tool`: Primary tool of choice
- `fallback_chain`: Ordered fallback tools
- `capability_preferences`: Capability-to-tool mappings
- `timeout_ms`: Overall routing timeout
- `max_retries`: Max retry attempts
- `circuit_breaker_enabled`: Whether to use circuit breaking

## License

Same as parent repository.
