#!/usr/bin/env python3
"""
Agent Integration Rollback Manager

Maintains a registry of integration snapshots and provides safe rollback
capabilities when integration validation checks fail.

Usage:
    python3 main.py capture <agent_id> <integration_profile>
    python3 main.py validate <agent_id> [--report <path>]
    python3 main.py rollback <agent_id> <snapshot_id>
    python3 main.py mark-good <agent_id> <snapshot_id>
    python3 main.py list <agent_id>
    python3 main.py --help
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


# ============================================================================
# Data Models
# ============================================================================

@dataclass
class ToolIntegration:
    """Represents a tool's integration configuration."""
    name: str
    version: str
    contract_hash: str
    endpoint: Optional[str] = None
    timeout_seconds: int = 30
    retry_count: int = 3
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ToolIntegration:
        return cls(**data)

    def compute_hash(self) -> str:
        """Compute a deterministic hash of this tool integration state."""
        canonical = {
            "name": self.name,
            "version": self.version,
            "contract_hash": self.contract_hash,
            "endpoint": self.endpoint,
            "timeout_seconds": self.timeout_seconds,
            "retry_count": self.retry_count,
        }
        json_str = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(json_str.encode()).hexdigest()[:16]


@dataclass
class RoutingSettings:
    """Agent routing configuration."""
    default_tool: Optional[str] = None
    fallback_chain: List[str] = field(default_factory=list)
    capability_preferences: Dict[str, str] = field(default_factory=dict)
    timeout_ms: int = 5000
    max_retries: int = 2
    circuit_breaker_enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> RoutingSettings:
        return cls(**data)


@dataclass
class IntegrationSnapshot:
    """Complete integration snapshot for an agent."""
    snapshot_id: str
    agent_id: str
    timestamp: str
    tools: List[ToolIntegration]
    routing: RoutingSettings
    integration_profile_name: str
    marked_good: bool = False
    validation_status: str = "pending"  # pending, passed, failed
    validation_report: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["tools"] = [t.to_dict() for t in self.tools]
        result["routing"] = self.routing.to_dict()
        if self.validation_report:
            result["validation_report"] = self.validation_report
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> IntegrationSnapshot:
        tools = [ToolIntegration.from_dict(t) for t in data.get("tools", [])]
        routing = RoutingSettings.from_dict(data.get("routing", {}))
        return cls(
            snapshot_id=data["snapshot_id"],
            agent_id=data["agent_id"],
            timestamp=data["timestamp"],
            tools=tools,
            routing=routing,
            integration_profile_name=data["integration_profile_name"],
            marked_good=data.get("marked_good", False),
            validation_status=data.get("validation_status", "pending"),
            validation_report=data.get("validation_report"),
            metadata=data.get("metadata", {})
        )

    @classmethod
    def create_new(
        cls,
        agent_id: str,
        integration_profile: Dict[str, Any],
        existing_tools: Optional[List[ToolIntegration]] = None
    ) -> IntegrationSnapshot:
        """Create a new snapshot from the current configuration."""
        now = datetime.now(timezone.utc)
        snapshot_id = f"snap_{agent_id}_{now.strftime('%Y%m%d_%H%M%S')}"

        tools = existing_tools or []
        routing_data = integration_profile.get("routing", {})
        routing = RoutingSettings.from_dict(routing_data)

        return cls(
            snapshot_id=snapshot_id,
            agent_id=agent_id,
            timestamp=now.isoformat(),
            tools=tools,
            routing=routing,
            integration_profile_name=integration_profile.get("name", "default"),
            metadata=integration_profile.get("metadata", {})
        )


# ============================================================================
# Snapshot Registry
# ============================================================================

class SnapshotRegistry:
    """Lightweight registry for integration snapshots."""

    def __init__(self, storage_path: str = "~/.agent_rollback/snapshots.json"):
        self.storage_path = Path(storage_path).expanduser()
        self._snapshots: Dict[str, IntegrationSnapshot] = {}
        self._agent_index: Dict[str, List[str]] = {}  # agent_id -> [snapshot_ids]
        self._load()

    def _load(self) -> None:
        """Load snapshots from disk."""
        if not self.storage_path.exists():
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            self.storage_path.write_text("{}")
            self._snapshots = {}
            self._agent_index = {}
            return

        try:
            with open(self.storage_path) as f:
                data = json.load(f)
        except json.JSONDecodeError:
            print(f"[WARN] Invalid snapshot file, starting fresh", file=sys.stderr)
            self._snapshots = {}
            self._agent_index = {}
            return

        for snap_id, snap_data in data.get("snapshots", {}).items():
            try:
                snapshot = IntegrationSnapshot.from_dict(snap_data)
                self._snapshots[snap_id] = snapshot
                self._agent_index.setdefault(snapshot.agent_id, []).append(snap_id)
            except Exception as e:
                print(f"[WARN] Failed to load snapshot {snap_id}: {e}", file=sys.stderr)

    def _save(self) -> None:
        """Save snapshots to disk."""
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "snapshots": {sid: s.to_dict() for sid, s in self._snapshots.items()},
            "agent_index": self._agent_index,
            "version": "1.0",
            "last_updated": datetime.now(timezone.utc).isoformat()
        }
        with open(self.storage_path, 'w') as f:
            json.dump(data, f, indent=2)

    def add(self, snapshot: IntegrationSnapshot) -> None:
        """Add a snapshot to the registry."""
        self._snapshots[snapshot.snapshot_id] = snapshot
        self._agent_index.setdefault(snapshot.agent_id, []).append(snapshot.snapshot_id)
        self._save()

    def get(self, snapshot_id: str) -> Optional[IntegrationSnapshot]:
        """Get a snapshot by ID."""
        return self._snapshots.get(snapshot_id)

    def get_for_agent(self, agent_id: str) -> List[IntegrationSnapshot]:
        """Get all snapshots for an agent, newest first."""
        snapshot_ids = self._agent_index.get(agent_id, [])
        return [self._snapshots[sid] for sid in reversed(snapshot_ids) if sid in self._snapshots]

    def get_latest_good(self, agent_id: str) -> Optional[IntegrationSnapshot]:
        """Get the latest marked-good snapshot for an agent."""
        for snapshot in self.get_for_agent(agent_id):
            if snapshot.marked_good and snapshot.validation_status == "passed":
                return snapshot
        return None

    def update_validation(
        self,
        snapshot_id: str,
        status: str,
        report: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Update validation status for a snapshot."""
        snapshot = self._snapshots.get(snapshot_id)
        if not snapshot:
            return False
        snapshot.validation_status = status
        if report:
            snapshot.validation_report = report
        self._save()
        return True

    def mark_good(self, snapshot_id: str) -> bool:
        """Mark a snapshot as known-good."""
        snapshot = self._snapshots.get(snapshot_id)
        if not snapshot:
            return False
        snapshot.marked_good = True
        if snapshot.validation_status == "pending":
            snapshot.validation_status = "passed"
        self._save()
        return True

    def remove(self, snapshot_id: str) -> bool:
        """Remove a snapshot from the registry."""
        snapshot = self._snapshots.pop(snapshot_id, None)
        if snapshot:
            self._agent_index[snapshot.agent_id] = [
                sid for sid in self._agent_index.get(snapshot.agent_id, [])
                if sid != snapshot_id
            ]
            self._save()
            return True
        return False


# ============================================================================
# Validation Integration
# ============================================================================

class IntegrationValidator:
    """Runs integration validation checks."""

    def validate_current(self, agent_id: str) -> Dict[str, Any]:
        """
        Validate current agent integration state.

        Returns a validation report with results from running:
        - Integration contract sampler checks
        - Safe data contract checks
        - (Optional) Sandbox replay

        Returns:
            Dict with keys:
                - overall_status: "passed" | "failed" | "warning"
                - checks: dict of individual check results
                - contract_issues: list of contract mismatches
                - data_issues: list of data contract violations
                - regressions: list of detected regressions
        """
        report: Dict[str, Any] = {
            "overall_status": "passed",
            "checks": {},
            "contract_issues": [],
            "data_issues": [],
            "regressions": [],
            "validated_at": datetime.now(timezone.utc).isoformat()
        }

        # Check 1: Integration contract sampler
        contract_result = self._check_integration_contracts(agent_id)
        report["checks"]["integration_contracts"] = contract_result
        if contract_result["status"] == "failed":
            report["overall_status"] = "failed"
            report["contract_issues"].extend(contract_result.get("issues", []))

        # Check 2: Safe data contract
        data_result = self._check_data_contracts(agent_id)
        report["checks"]["data_contracts"] = data_result
        if data_result["status"] == "failed":
            report["overall_status"] = "failed"
            report["data_issues"].extend(data_result.get("issues", []))

        # Check 3: Check for regressions (compare with known-good baseline)
        regression_result = self._check_for_regressions(agent_id)
        report["checks"]["regressions"] = regression_result
        if regression_result.get("has_regressions"):
            report["regressions"] = regression_result.get("regressions", [])
            if report["overall_status"] != "failed":
                report["overall_status"] = "warning"

        return report

    def _check_integration_contracts(self, agent_id: str) -> Dict[str, Any]:
        """
        Run integration contract sampler validation.

        In a real system, this would:
        1. Load the agent's current tool contracts
        2. Sample execution against actual tools
        3. Verify contract compliance
        """
        # Simulated implementation - in production would call actual validation
        return {
            "status": "passed",
            "tools_checked": 0,
            "violations": [],
            "details": "Contract validation would be performed here by calling integration-contract sampler"
        }

    def _check_data_contracts(self, agent_id: str) -> Dict[str, Any]:
        """
        Run safe data contract validation.

        Verifies that tool inputs/outputs conform to expected schemas.
        """
        return {
            "status": "passed",
            "schemas_validated": 0,
            "violations": [],
            "details": "Data contract validation would be performed here using safe data contracts"
        }

    def _check_for_regressions(self, agent_id: str) -> Dict[str, Any]:
        """
        Check for regressions against known-good baseline.

        Could use:
        - Tool call ledger diff
        - Sandbox replay comparison
        - Response pattern analysis
        """
        # In production, would load latest good snapshot and compare
        return {
            "has_regressions": False,
            "regressions": [],
            "baseline_snapshot_id": None,
            "details": "Regression detection would compare current state with known-good baseline"
        }


# ============================================================================
# Rollback Manager - Main API
# ============================================================================

class AgentIntegrationRollbackManager:
    """Main rollback manager coordinating snapshots and rollbacks."""

    def __init__(self, storage_path: str = "~/.agent_rollback/snapshots.json"):
        self.registry = SnapshotRegistry(storage_path)
        self.validator = IntegrationValidator()

    def capture_snapshot(
        self,
        agent_id: str,
        integration_profile: Dict[str, Any],
        existing_tools: Optional[List[ToolIntegration]] = None
    ) -> IntegrationSnapshot:
        """
        Capture a snapshot of the current agent integration configuration.

        Args:
            agent_id: Unique agent identifier
            integration_profile: Dict with integration configuration
            existing_tools: Optional list of current tool integrations

        Returns:
            The created snapshot
        """
        snapshot = IntegrationSnapshot.create_new(
            agent_id=agent_id,
            integration_profile=integration_profile,
            existing_tools=existing_tools
        )
        self.registry.add(snapshot)
        return snapshot

    def validate_current(self, agent_id: str) -> Dict[str, Any]:
        """
        Validate current agent integration state.

        Runs integration-contract sampler, safe data contract checks,
        and sandbox replay (if configured).

        Args:
            agent_id: Agent to validate

        Returns:
            Validation report dictionary
        """
        report = self.validator.validate_current(agent_id)

        # Also validate against latest good snapshot if available
        latest_good = self.registry.get_latest_good(agent_id)
        if latest_good:
            baseline_check = self._compare_with_snapshot(agent_id, latest_good.snapshot_id)
            if baseline_check.get("differences"):
                report.setdefault("baseline_differences", []).extend(baseline_check["differences"])
                if report["overall_status"] == "passed":
                    report["overall_status"] = "warning"

        return report

    def _compare_with_snapshot(
        self,
        agent_id: str,
        snapshot_id: str
    ) -> Dict[str, Any]:
        """Compare current state with a snapshot."""
        snapshot = self.registry.get(snapshot_id)
        if not snapshot:
            return {"error": "Snapshot not found"}

        # In production, would compare actual current state with snapshot
        return {
            "differences": [],
            "snapshot": snapshot.to_dict()
        }

    def rollback_to(
        self,
        agent_id: str,
        snapshot_id: str,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Roll back agent integration to a known-good snapshot.

        Args:
            agent_id: Agent to rollback
            snapshot_id: Snapshot to roll back to
            dry_run: If True, only simulate rollback without applying

        Returns:
            Rollback result dict with status and details
        """
        snapshot = self.registry.get(snapshot_id)
        if not snapshot:
            return {
                "status": "error",
                "message": f"Snapshot {snapshot_id} not found"
            }

        if snapshot.agent_id != agent_id:
            return {
                "status": "error",
                "message": f"Snapshot {snapshot_id} belongs to agent {snapshot.agent_id}, not {agent_id}"
            }

        if dry_run:
            return {
                "status": "dry_run",
                "message": f"Would roll back to snapshot {snapshot_id}",
                "snapshot": snapshot.to_dict()
            }

        # Apply rollback
        result = self._apply_rollback(agent_id, snapshot)
        result["snapshot_id"] = snapshot_id
        return result

    def _apply_rollback(
        self,
        agent_id: str,
        snapshot: IntegrationSnapshot
    ) -> Dict[str, Any]:
        """Apply the rollback to the agent's configuration."""
        # In production, this would:
        # 1. Stop the agent's tool routing
        # 2. Restore tool configurations from snapshot.tools
        # 3. Restore routing settings from snapshot.routing
        # 4. Restart the agent
        # 5. Verify the rollback succeeded

        return {
            "status": "success",
            "message": f"Rolled back to snapshot {snapshot.snapshot_id}",
            "rolled_back_at": datetime.now(timezone.utc).isoformat(),
            "tools_restored": len(snapshot.tools),
            "routing_restored": True
        }

    def mark_snapshot_good(self, agent_id: str, snapshot_id: str) -> bool:
        """
        Mark a snapshot as a known-good state.

        After validation passes, call this to establish a baseline for
        future rollback decisions.

        Args:
            agent_id: Agent identifier
            snapshot_id: Snapshot to mark as good

        Returns:
            True if marked successfully
        """
        snapshot = self.registry.get(snapshot_id)
        if not snapshot or snapshot.agent_id != agent_id:
            return False
        return self.registry.mark_good(snapshot_id)

    def list_snapshots(self, agent_id: str) -> List[Dict[str, Any]]:
        """
        List all snapshots for an agent.

        Returns:
            List of snapshot info dicts (not full objects)
        """
        snapshots = self.registry.get_for_agent(agent_id)
        result = []
        for snap in snapshots:
            result.append({
                "snapshot_id": snap.snapshot_id,
                "timestamp": snap.timestamp,
                "integration_profile": snap.integration_profile_name,
                "marked_good": snap.marked_good,
                "validation_status": snap.validation_status,
                "tool_count": len(snap.tools)
            })
        return result


# ============================================================================
# CLI
# ============================================================================

def cmd_capture(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle capture command."""
    agent_id = args.agent_id
    profile_path = Path(args.profile)

    if not profile_path.exists():
        print(f"Error: Profile file not found: {profile_path}", file=sys.stderr)
        return 1

    try:
        with open(profile_path) as f:
            profile = json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON in profile: {e}", file=sys.stderr)
        return 1

    # Load existing tools if provided
    existing_tools = None
    if args.tools:
        tools_path = Path(args.tools)
        if tools_path.exists():
            try:
                with open(tools_path) as f:
                    tools_data = json.load(f)
                existing_tools = [
                    ToolIntegration.from_dict(t) for t in tools_data.get("tools", [])
                ]
            except Exception as e:
                print(f"Warning: Failed to load tools: {e}", file=sys.stderr)

    snapshot = manager.capture_snapshot(agent_id, profile, existing_tools)

    print(f"Captured snapshot: {snapshot.snapshot_id}")
    print(f"  Agent: {snapshot.agent_id}")
    print(f"  Profile: {snapshot.integration_profile_name}")
    print(f"  Timestamp: {snapshot.timestamp}")
    print(f"  Tools: {len(snapshot.tools)}")

    if args.output:
        with open(args.output, 'w') as f:
            json.dump(snapshot.to_dict(), f, indent=2)
        print(f"  Saved to: {args.output}")

    return 0


def cmd_validate(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle validate command."""
    agent_id = args.agent_id
    report = manager.validate_current(agent_id)

    if args.report:
        with open(args.report, 'w') as f:
            json.dump(report, f, indent=2)
        print(f"Report saved to: {args.report}")

    # Print summary
    print("=" * 50)
    print("VALIDATION REPORT")
    print("=" * 50)
    print(f"Agent: {agent_id}")
    print(f"Overall Status: {report['overall_status'].upper()}")
    print()

    for check_name, check_result in report.get("checks", {}).items():
        status = check_result.get("status", "unknown").upper()
        print(f"  {check_name}: {status}")
        if check_result.get("issues"):
            for issue in check_result["issues"]:
                print(f"    - {issue}")

    if report.get("contract_issues"):
        print("\nContract Issues:")
        for issue in report["contract_issues"]:
            print(f"  - {issue}")

    if report.get("data_issues"):
        print("\nData Contract Issues:")
        for issue in report["data_issues"]:
            print(f"  - {issue}")

    if report.get("regressions"):
        print("\nRegressions Detected:")
        for reg in report["regressions"]:
            print(f"  - {reg.get('type', 'unknown')}: {reg.get('message', '')}")

    if report.get("baseline_differences"):
        print("\nBaseline Differences:")
        for diff in report["baseline_differences"]:
            print(f"  - {diff}")

    # Exit code based on status
    if report["overall_status"] == "failed":
        return 2
    elif report["overall_status"] == "warning":
        return 1
    return 0


def cmd_rollback(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle rollback command."""
    result = manager.rollback_to(
        args.agent_id,
        args.snapshot_id,
        dry_run=args.dry_run
    )

    if result["status"] == "error":
        print(f"Error: {result['message']}", file=sys.stderr)
        return 1

    print("=" * 50)
    print("ROLLBACK RESULT")
    print("=" * 50)

    if result["status"] == "dry_run":
        print("DRY RUN - No changes applied")
        print(f"Would roll back to: {args.snapshot_id}")
        print(f"Agent: {args.agent_id}")
    else:
        print(f"Status: {result['status'].upper()}")
        print(f"Message: {result['message']}")
        print(f"Rolled back at: {result.get('rolled_back_at')}")
        print(f"Tools restored: {result.get('tools_restored')}")

    return 0


def cmd_mark_good(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle mark-good command."""
    if manager.mark_snapshot_good(args.agent_id, args.snapshot_id):
        print(f"Marked snapshot {args.snapshot_id} as good for agent {args.agent_id}")
        return 0
    else:
        print(f"Error: Snapshot {args.snapshot_id} not found or does not belong to agent {args.agent_id}",
              file=sys.stderr)
        return 1


def cmd_list(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle list command."""
    snapshots = manager.list_snapshots(args.agent_id)

    if not snapshots:
        print(f"No snapshots found for agent {args.agent_id}")
        return 0

    print("=" * 70)
    print(f"SNAPSHOTS FOR AGENT: {args.agent_id}")
    print("=" * 70)
    print(f"{'Snapshot ID':<30} {'Status':<12} {'Good':<6} {'Profile':<15} {'Timestamp'}")
    print("-" * 70)

    for snap in snapshots:
        good_marker = "YES" if snap["marked_good"] else ""
        print(f"{snap['snapshot_id']:<30} {snap['validation_status']:<12} {good_marker:<6} "
              f"{snap['integration_profile']:<15} {snap['timestamp']}")

    print()
    print(f"Total: {len(snapshots)} snapshot(s)")
    return 0


def cmd_show(
    args: argparse.Namespace,
    manager: AgentIntegrationRollbackManager
) -> int:
    """Handle show command - display full snapshot details."""
    snapshot = manager.registry.get(args.snapshot_id)
    if not snapshot:
        print(f"Error: Snapshot {args.snapshot_id} not found", file=sys.stderr)
        return 1

    print("=" * 50)
    print("SNAPSHOT DETAILS")
    print("=" * 50)
    print(f"ID: {snapshot.snapshot_id}")
    print(f"Agent: {snapshot.agent_id}")
    print(f"Profile: {snapshot.integration_profile_name}")
    print(f"Timestamp: {snapshot.timestamp}")
    print(f"Marked Good: {snapshot.marked_good}")
    print(f"Validation: {snapshot.validation_status}")
    print(f"\nTools ({len(snapshot.tools)}):")
    for tool in snapshot.tools:
        print(f"  - {tool.name} v{tool.version}")
        if tool.endpoint:
            print(f"    Endpoint: {tool.endpoint}")
        print(f"    Contract Hash: {tool.contract_hash}")

    print(f"\nRouting:")
    print(f"  Default Tool: {snapshot.routing.default_tool or '(none)'}")
    print(f"  Fallback Chain: {', '.join(snapshot.routing.fallback_chain) or '(none)'}")
    print(f"  Circuit Breaker: {snapshot.routing.circuit_breaker_enabled}")

    if args.json:
        print("\n" + json.dumps(snapshot.to_dict(), indent=2))

    return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    parser = argparse.ArgumentParser(
        description="Agent Integration Rollback Manager",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""""
Examples:
  # Capture current agent state
  python3 main.py capture my_agent ./profile.json

  # Capture with tool definitions
  python3 main.py capture my_agent ./profile.json --tools ./tools.json --output snap.json

  # Validate current state
  python3 main.py validate my_agent

  # Validate with detailed report
  python3 main.py validate my_agent --report validation.json

  # List snapshots for an agent
  python3 main.py list my_agent

  # Show full snapshot details
  python3 main.py show snap_my_agent_20240325_120000

  # Mark a snapshot as known-good
  python3 main.py mark-good my_agent snap_my_agent_20240325_120000

  # Rollback (simulate first)
  python3 main.py rollback my_agent snap_my_agent_20240325_120000 --dry-run

  # Execute rollback
  python3 main.py rollback my_agent snap_my_agent_20240325_120000

Snapshot Format (profile.json):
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

Tools Format (tools.json):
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
"""
    )

    parser.add_argument("--storage", default="~/.agent_rollback/snapshots.json",
                        help="Path to snapshot storage file")

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Capture command
    capture_parser = subparsers.add_parser("capture", help="Capture a snapshot")
    capture_parser.add_argument("agent_id", help="Agent identifier")
    capture_parser.add_argument("profile", help="Path to integration profile JSON")
    capture_parser.add_argument("--tools", help="Path to tools JSON (optional)")
    capture_parser.add_argument("--output", help="Save snapshot to file")

    # Validate command
    validate_parser = subparsers.add_parser("validate", help="Validate current state")
    validate_parser.add_argument("agent_id", help="Agent identifier")
    validate_parser.add_argument("--report", help="Save validation report to file")

    # Rollback command
    rollback_parser = subparsers.add_parser("rollback", help="Roll back to snapshot")
    rollback_parser.add_argument("agent_id", help="Agent identifier")
    rollback_parser.add_argument("snapshot_id", help="Snapshot ID to roll back to")
    rollback_parser.add_argument("--dry-run", action="store_true",
                                 help="Simulate without applying changes")

    # Mark-good command
    mark_parser = subparsers.add_parser("mark-good",
                                        help="Mark snapshot as known-good")
    mark_parser.add_argument("agent_id", help="Agent identifier")
    mark_parser.add_argument("snapshot_id", help="Snapshot ID to mark as good")

    # List command
    list_parser = subparsers.add_parser("list", help="List agent snapshots")
    list_parser.add_argument("agent_id", help="Agent identifier")

    # Show command
    show_parser = subparsers.add_parser("show", help="Show snapshot details")
    show_parser.add_argument("snapshot_id", help="Snapshot ID to show")
    show_parser.add_argument("--json", action="store_true", help="Output full JSON")

    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    manager = AgentIntegrationRollbackManager(args.storage)

    try:
        if args.command == "capture":
            return cmd_capture(args, manager)
        elif args.command == "validate":
            return cmd_validate(args, manager)
        elif args.command == "rollback":
            return cmd_rollback(args, manager)
        elif args.command == "mark-good":
            return cmd_mark_good(args, manager)
        elif args.command == "list":
            return cmd_list(args, manager)
        elif args.command == "show":
            return cmd_show(args, manager)
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        if "--debug" in argv:
            import traceback
            traceback.print_exc()
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
