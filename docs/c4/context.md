# C4 level 1: System context

Owner: Sagor. What SARDAR OPS AI is, who uses it, and what it talks to. The diagram is Mermaid, so it renders on GitHub.

```mermaid
flowchart TB
    sre["SRE on call<br/>[person]<br/>confirms causes, approves actions"]
    platform["Platform engineer<br/>[person]<br/>owns mesh config, autonomy, kill switch"]
    owner["Service owner<br/>[person]<br/>reads impact and cause for their service"]
    manager["Engineering manager<br/>[person]<br/>reads severity, budgets, history"]

    sardar["SARDAR OPS AI<br/>[software system]<br/>Bounded incident commander for the Kolapata Pay mesh:<br/>Collect, Observe, Correlate, Attribute, Decide,<br/>Remediate, Verify, Learn"]

    telemetry["Mesh telemetry<br/>[external; fixtures in the demo]<br/>Envoy/Istio counters, access logs, OTLP traces"]
    changes["Change sources<br/>[external; fixtures in the demo]<br/>git, GitOps controller events, k8s audit, feature flags"]
    gitops["Mesh and GitOps controller<br/>[external; simulated in the demo]<br/>config objects, sync, self-heal"]
    llm["Anthropic Claude API<br/>[external, optional]<br/>proposes attributions and narratives;<br/>the rules adapter replaces it when absent"]

    sre & platform & owner & manager -->|"browser, role switcher"| sardar
    telemetry -->|"metrics, logs, traces (read only, bounded polling)"| sardar
    changes -->|"change events"| sardar
    sardar -->|"recovery action (after safety chain and approval); revert PR planned"| gitops
    gitops -->|"sync state, controller reverts"| sardar
    sardar -->|"prompts with untrusted data fenced (HTTPS)"| llm
```

## Notes

- Nothing outside the system can change incident state. Telemetry and change events are read-only inputs. The model only proposes, and only the safety chain plus a human (at autonomy L1) can let an action run. See [ADR-0004](../adr/0004-guardrails-outside-model.md).
- In the demo the external systems are replaced: telemetry and change events come from the organizer fixtures (`pset_final/fixtures`, replayed per scenario), and the mesh and GitOps controller are simulated (`adapters/remediation/simulated_cluster.py`, `adapters/metrics/sim_telemetry.py`). Which adapter serves each port is a config value (`config/adapters.yaml`); the metrics port also has a Prometheus adapter, and the reasoning port has `llm`, `rules` and `fault` (statement §19 "swap live").
- The platform watches itself too: its own spans, request SLO and three alerts (R13). See the [container diagram](container.md).
