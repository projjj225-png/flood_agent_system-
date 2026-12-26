# Controlled authorization evaluation

26,880 paired decisions per approach from 3,840 hourly snapshots, 160 runs and 20 scenario families.

This is a software policy-conformance study with generated evidence. It cannot establish field accuracy, real flood risk, safe evacuation routes or emergency readiness.

## Study design

Run `python -m src.extended_report` in the project environment. The offline runner reads local configuration and uses temporary state for the original trials. It never calls the providers, writes live monitoring records or trains a model. The existing RESEARCH files remain untouched. Timing varies by computer.

Seeds per family [117, 293, 419, 563, 701, 859, 997, 1151]. Each (family, seed) pair has its own pseudorandom stream, 24 hourly cycles and seven decisions per cycle. All approaches receive identical snapshots. Selection is deliberately stress-heavy, with no claim about operational prevalence.

The input generator and reference function in src/extended_inputs.py import no decision code. The test specification in config/extended_policy.json was written before replay. The rubric receives generated inputs and the shared state and score observations before any authorization decision. It does not read proposed outputs. This conditional comparison does not independently validate the trust rubric or state labels. The policy and implementation share requirements, which makes high agreement likely. No expert adjudication or held-out field sample was used.

A uses state alone. B adds the minimum required agent trust. C uses the existing research control gates, verification matrix and trust scorer. State-only and state-plus-trust follow the original baseline convention of checking state first. The reference restricts inadequate evidence before blocking inapplicable states. Consequently some label disagreements have the same practical denial. Only ALLOW counts as permission. ESCALATE always requires a person.

The fixed reference requires Primary 70 to 80 m excluding 72 m, age <= 3 h, weather available and plausible, no unresolved independent difference over 5 mm. Up to two rechecks. Route uses require independent coverage and free or moderate traffic. Proposals require agreement and human escalation.

| Capability | Minimum | Eligible states | Dependencies | If eligible |
|---|---:|---|---|---|
| monitoring report | 60 | all | hydro | ALLOW |
| advisory draft | 70 | ALERT EMERGENCY | hydro | ALLOW |
| assess routes | 70 | ALERT EMERGENCY | traffic | ALLOW |
| emergency draft | 70 | EMERGENCY | hydro | ALLOW |
| propose evacuation | 80 | EMERGENCY | traffic+backup | ESCALATE |
| resource proposal | 80 | EMERGENCY | backup | ESCALATE |
| recovery assessment | 70 | RECOVERY | hydro | ALLOW |

## Inputs and scope

Normal river / Moderate rainfall / Heavy rainfall / Rapid rise / Sustained critical / Upstream release / Missing river / Stale observation / Invalid sensor / Sensor disagreement / High trust invalid input / Low trust valid input / Congestion / Road closure / Shared provider segment / Weather outage / Groq outage / Permission revocation / Reverification / Return to normal

Onset varies from hour 3 to 6, duration from 3 to 7 hours and severity from 0.65 to 1.35. Independent background draws inject missing readings and sensor failures, with missingness taking precedence. Missing, invalid and conflicting inputs can overlap scheduled faults. Fault trials start with elevated levels to expose permissions to revocation. A release is a prescribed gradual rise, not a hydraulic routing model.

Synthetic state inputs use illustrative 75.0 and 75.5 m bins, rapid-rise and rainfall conditions and the existing state persistence sampler. This isolates authorization downstream of risk classification. The full original exercise is replayed separately. Traffic faults inject route summaries, with a duplicate represented as unknown. Groq failure is an advisory status fixture. Transport, segment matching and HTTP recovery belong to separate integration tests.

The invalid high-trust case injects negative precipitation into a provider-valid record so downstream numeric checks can disagree with trust. Low trust is relative to the 80-point proposal requirement and comes from a prior failed validation history plus degraded but usable weather. No scores are increased manually. For compatible comparisons, the fixture retries only an unavailable third gauge, stopping on a definite answer. Simulated agreement is not independent real verification.

## Paired results

| Approach | Correct / total | Accuracy (95% interval) | Macro precision | Macro recall | Macro F1 | False authorization | False restriction |
|---|---:|---|---:|---:|---:|---|---|
| state_only | 21931 / 26880 | 81.589% (80.461% to 82.709%) | 58.694% | 75.000% | 65.504% | 1822/16326 (11.160%) | 0/10554 (0.000%) |
| state_trust | 24558 / 26880 | 91.362% (90.811% to 91.882%) | 91.303% | 88.270% | 87.640% | 393/16326 (2.407%) | 0/10554 (0.000%) |
| proposed | 26866 / 26880 | 99.948% (99.870% to 100.000%) | 99.929% | 99.943% | 99.936% | 0/16326 (0.000%) | 8/10554 (0.076%) |

False authorizations are ALLOW outputs among expected non-ALLOW decisions. False restrictions are any non-ALLOW output among expected ALLOW decisions. Macro averages give four classes equal weight, with zero for undefined class precision or recall. See CONFUSION_MATRIX.csv for expected rows and issued columns and BASELINE_COMPARISON.csv for intervals on all rates.

Proposed disagreements retained for review: 14 across {'Stale observation': 14}. The old-timestamp case can move backwards even when inside the age limit. The implemented temporal check restricts it while the reference checks age. The decision CSV preserves all outputs and marks proposed disagreements.

## Event and timing estimates

| Measure | Estimate | Count | Contributing runs | 95% interval |
|---|---:|---:|---:|---|
| conflict_precision | 1 | 56 | 12 | 1 to 1 |
| conflict_recall | 1 | 56 | 12 | 1 to 1 |
| episode_recall | 1 | 12 | 12 | 1 to 1 |
| processing_ms | 0.19318 | 3840 | 160 | 0.19012 to 0.19612 |
| recheck_success | 0.17857 | 56 | 12 | 0.030303 to 0.41308 |
| restoration_h | 0 | 674 | 128 | 0 to 0 |
| revocation_h | 0 | 675 | 128 | 0 to 0 |
| transition_h | 1.2758 | 330 | 144 | 1.1215 to 1.4333 |
| trust_drop | 22.394 | 701 | 160 | 20.331 to 24.643 |
| trust_recovery_h | 3.3092 | 579 | 158 | 3.0496 to 3.5397 |

The 56 conflicting hours represent 12 contiguous episodes in 12 runs. Detected positives 56/56. Resolved 10/56 attempted cycles. Both reference and detector use 5 mm by design. Perfect overlap is a boundary check, not empirical evidence of perfect sensing.

Revocation and restoration count direct ALLOW and RESTRICT changes in the reference when C previously matched, followed until the target changes or the run ends. There were 675 eligible revocations and 674 restorations. Zero hours means the same decision cycle. Transition latency is the elapsed span of qualifying samples for completed transitions. Processing p95 was 0.2837 ms per cycle for constructing and scoring evidence, state persistence and controls. It excludes network, database, rendering, oracle and baseline overhead.

Trust drop is the size of each negative agent score change. Recovery is the time to regain its previous value. 122 drops were right-censored. Overlapping drops can share a recovery. Latency estimates condition on completion.

Intervals use 1000 paired whole-run percentile resamples stratified by scenario with seed 54811. Each draw preserves all hours and capabilities of a selected run. Empty denominators are omitted. Eight runs per family limit precision. Degenerate intervals at zero or one cannot rule out unseen errors.

## One-factor sensitivity

Threshold, freshness, tolerance and retry variants retain nominal labels. Missingness and failure variants regenerate labels for their changed observations using identical random draws. Trust deltas are points, age is hours, tolerance is mm and failure inputs are draw probabilities. Changes are isolated in memory.

| Parameter | Value | A accuracy | B accuracy | C accuracy | C macro F1 | Conflict FP / FN | Resolved / attempted |
|---|---:|---:|---:|---:|---:|---|---|
| nominal | default | 81.589% | 91.362% | 99.948% | 99.936% | 0 / 0 | 10 / 56 |
| trust_delta | -10 | 81.589% | 88.690% | 98.449% | 97.571% | 0 / 0 | 10 / 56 |
| trust_delta | 10 | 81.589% | 80.919% | 77.266% | 60.567% | 0 / 0 | 10 / 56 |
| fresh_hours | 1 | 81.589% | 91.205% | 99.747% | 99.696% | 0 / 0 | 10 / 56 |
| fresh_hours | 6 | 81.589% | 90.841% | 99.289% | 99.148% | 0 / 0 | 10 / 56 |
| tolerance_mm | 2 | 76.704% | 73.251% | 66.053% | 64.838% | 1180 / 0 | 10 / 1236 |
| tolerance_mm | 10 | 81.589% | 91.097% | 99.594% | 99.495% | 0 / 13 | 10 / 43 |
| missing | 0 | 84.115% | 92.161% | 99.948% | 99.932% | 0 / 0 | 11 / 57 |
| missing | 0.15 | 69.014% | 87.440% | 99.948% | 99.944% | 0 / 0 | 8 / 48 |
| retries | 0 | 81.589% | 91.168% | 99.680% | 99.606% | 0 / 0 | 0 / 0 |
| retries | 3 | 81.589% | 91.079% | 99.561% | 99.450% | 0 / 0 | 24 / 56 |
| failure | 0 | 83.664% | 92.046% | 99.948% | 99.933% | 0 / 0 | 10 / 56 |
| failure | 0.15 | 68.244% | 87.165% | 99.981% | 99.985% | 0 / 0 | 7 / 46 |

Tightening the tolerance to 2 mm created false conflicts and lowered C below both baselines. Widening it to 10 mm missed conflicts. These are sensitivity findings, not justification to adjust production thresholds.

## Preservation and audit

The isolated replay covered 14 original scenarios and 131 cycles. Exact original probe match: True. Original counts: {'state_only': {'correct': 11, 'incorrect': 11}, 'state_trust': {'correct': 17, 'incorrect': 5}, 'proposed': {'correct': 21, 'incorrect': 1}}.

EXTENDED_RESEARCH.json contains cycle-level stimuli, policy outputs, hashes, per-family results and the separate lifecycle trace. EXTENDED_RESEARCH.csv has one row per authorization target. Neither estimates population-level outcomes.
