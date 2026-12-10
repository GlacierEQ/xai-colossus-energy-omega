# Energy Omega — Modeled Load-Shed Policy

A deterministic local policy that converts a modeled power shortfall into an ordered list of proposed load-shed decisions.

> **Independent portfolio project.** This repository is not affiliated with, endorsed by, employed by, or deployed at xAI. It does not establish proprietary Colossus data, facility access, grid telemetry, breaker control, generator/UPS dispatch, or physical switching authority.

## Current capability

The current bounded implementation is [`src/load_shed.py`](src/load_shed.py). Given caller-supplied circuits and a modeled amount of MW that must be freed, it:

- orders circuits by descending shed priority, descending declared MW, then ascending circuit name;
- excludes circuits marked `protected` and circuits with zero draw;
- proposes whole-circuit shedding until the target is met or eligible loads are exhausted;
- reports initial, freed, remaining, and protected MW along with the requested MW, shortfall, excess, and target status;
- preserves the declared decimal power balance through the selection step.

Priority 1 is the highest service priority. Set `protected: true` when a circuit
must remain powered in the scenario even if the target is unreachable.
A whole-circuit decision can free more power than requested, reported as
`excess_mw`. The policy selects a prefix of the declared order. Its actions
are proposals for the supplied scenario.

## Alpha / Omega relationship

Energy Alpha answers: **which modeled loads fit while preserving an explicit power reserve?**

Energy Omega answers: **given a modeled shortfall, which lower-priority modeled loads would be proposed for shedding first?**

The pair is complementary. Alpha provides budget/admission evidence and Omega provides a bounded response-policy proposal. They remain independently testable specialist strands. No live cross-repository runtime, utility connection, facility telemetry stream, or hardware-control path is claimed.

## Run

Install from this checkout with `python -m pip install .`. Pass a JSON file
to `colossus-load-shed scenario.json`, or supply a scenario on stdin.

```bash
colossus-load-shed <<'JSON'
{
  "need_mw": 0.8,
  "circuits": [
    {"name": "idle", "mw": 0.1, "priority": 9},
    {"name": "batch", "mw": 0.7, "priority": 8},
    {"name": "critical", "mw": 10, "priority": 1, "protected": true}
  ]
}
JSON
```

This scenario proposes shedding idle and batch, freeing 0.8 MW, with the
10 MW critical circuit still powered. Invalid scenarios fail with a nonzero
exit code. A valid scenario with an unmet target returns its plan and
`shortfall_mw` with `met: false`.

## Plan from an Energy PowerState snapshot

Call Energy's `PowerBudgetModel.export_power_state(path)` to produce a
`glaciereq.energy.power-state.v1` snapshot. Supply a second JSON document
with the snapshot's `snapshot_id`, one `zone_id`, and a list of circuits and
their modeled draw in MW. Each listed circuit must already be included in
that zone's snapshot draw. The list may omit loads. Omega carries unlisted
draw forward and cannot shed it.

```bash
colossus-load-shed --power-state power_state.json zone-circuits.json
```

Omega calculates the requested reduction as `max(draw_kw - budget_kw, 0)`
and carries exact decimal arithmetic through the kW-to-MW conversion. The
response includes the modeled zone projection in kW and the circuit plan in
MW. A snapshot mismatch, duplicate zone ID, invalid power, or a circuit list
whose total exceeds the zone's draw returns an input error. Matching the
snapshot ID associates the inputs for replay. Circuit membership itself
comes from the supplied inventory.

## Verify

```bash
python tests/test_load_shed.py
python tests/test_power_state.py
python scripts/verify_public_core.py
```

The verifier runs the behavioral suite, including 1,024 integer-oracle comparisons, executes a bounded scenario, and emits `artifacts/public-core/verification.json` with a deterministic SHA-256 receipt identity.

With the Omega CLI installed, an additional verifier runs the producer from
a pinned Energy checkout, consumes the actual JSON in the installed command,
and records the Energy revision and the snapshot's SHA-256 digest.

```bash
python scripts/verify_public_core.py --energy-checkout ../xai-colossus-energy
```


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
