# Energy Omega — Modeled Load-Shed Policy

A deterministic local policy that converts a modeled power shortfall into an ordered list of proposed load-shed decisions.

> **Independent portfolio project.** This repository is not affiliated with, endorsed by, employed by, or deployed at xAI. It does not establish proprietary Colossus data, facility access, grid telemetry, breaker control, generator/UPS dispatch, or physical switching authority.

## Current capability

The current bounded implementation is [`src/load_shed.py`](src/load_shed.py). Given caller-supplied circuits and a modeled amount of MW that must be freed, it:

- orders circuits deterministically by declared shed priority and modeled MW;
- proposes lower-priority loads before protected loads;
- accumulates modeled MW until the requested shortfall is met or candidates are exhausted;
- reports the proposed actions, modeled MW freed, whether the target was met, and the `omega` strand identity;
- performs zero grid queries, telemetry reads, breaker commands, transfer operations, or other external actions.

The returned `actions` array is a modeled decision record, not physical actuation.

## Alpha / Omega relationship

Energy Alpha answers: **which modeled loads fit while preserving an explicit power reserve?**

Energy Omega answers: **given a modeled shortfall, which lower-priority modeled loads would be proposed for shedding first?**

The pair is complementary. Alpha provides budget/admission evidence and Omega provides a bounded response-policy proposal. They remain independently testable specialist strands. No live cross-repository runtime, utility connection, facility telemetry stream, or hardware-control path is claimed.

## Verify

```bash
python tests/test_load_shed.py
python scripts/verify_public_core.py
```

The verifier runs the repository-owned behavioral test, executes a bounded scenario, and emits `artifacts/public-core/verification.json` with a deterministic SHA-256 receipt identity.

## Machine contract

```yaml
schema: glaciereq.component-surface.v1
repository: GlacierEQ/xai-colossus-energy-omega
branch: master
role: SPECIALIST_COMPONENT
capability: modeled_load_shed_policy
evidence_level: TEST
external_queries: 0
external_actions: 0
grid_telemetry: false
hardware_actuation: false
runtime_pairing_with_alpha: false
company_affiliation_claim: false
```

## Preserved lineage

Older experimental generator, UPS, automatic-transfer, emergency-power, predictive-maintenance, MCP, and mesh-oriented material may remain elsewhere in repository history or non-selected surfaces. Those concepts are preserved as lineage and challenger/donor material; they are not promoted into present-tense operational claims without separate implementation and evidence.

## Evidence boundary

This repository does not establish:

- xAI affiliation, employment, endorsement, proprietary access, or production deployment;
- live grid, utility, facility, generator, UPS, switchgear, PDU, rack, or GPU power telemetry;
- breaker, transfer-switch, generator, UPS, rack, or GPU actuation;
- production load shedding, automatic source transfer, islanding, demand response, or market dispatch;
- measured availability, savings, performance, reliability, or safety outcomes;
- validation at a particular datacenter scale;
- live Alpha runtime pairing, MCP, APEX, AKOS, or agent-mesh connectivity.

The current product is a local **modeled load-shed policy**, with its stronger historical ideas preserved for future evidence-backed evolution.
