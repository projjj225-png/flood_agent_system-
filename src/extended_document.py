"""Write the experimental record from measured outputs, including adverse results."""
from src.extended_inputs import ROOT


def document(s):
    r=s["metrics"]
    plan=s["plan"]
    def pct(v): return f"{v*100:.3f}%"
    def ci(v): return " to ".join(pct(z) for z in v)
    def show(v): return f"{v:.5g}"
    text=["# Controlled authorization evaluation",
        f"{s['decisions']:,} paired decisions per approach from {s['cycles']:,} hourly snapshots, {s['runs']} runs and {len(s['scenarios'])} scenario families.",
        "This is a software policy-conformance study with generated evidence. It cannot establish field accuracy, real flood risk, safe evacuation routes or emergency readiness.",
        "## Study design",
        "Run `python -m src.extended_report` in the project environment. The offline runner reads local configuration and uses temporary state for the original trials. It never calls the providers, writes live monitoring records or trains a model. The existing RESEARCH files remain untouched. Timing varies by computer.",
        f"Seeds per family {plan['seeds']}. Each (family, seed) pair has its own pseudorandom stream, 24 hourly cycles and seven decisions per cycle. All approaches receive identical snapshots. Selection is deliberately stress-heavy, with no claim about operational prevalence.",
        "The input generator and reference function in src/extended_inputs.py import no decision code. The test specification in config/extended_policy.json was written before replay. The rubric receives generated inputs and the shared state and score observations before any authorization decision. It does not read proposed outputs. This conditional comparison does not independently validate the trust rubric or state labels. The policy and implementation share requirements, which makes high agreement likely. No expert adjudication or held-out field sample was used.",
        "A uses state alone. B adds the minimum required agent trust. C uses the existing research control gates, verification matrix and trust scorer. State-only and state-plus-trust follow the original baseline convention of checking state first. The reference restricts inadequate evidence before blocking inapplicable states. Consequently some label disagreements have the same practical denial. Only ALLOW counts as permission. ESCALATE always requires a person.",
        "The fixed reference requires " + plan["evidence"],
        "| Capability | Minimum | Eligible states | Dependencies | If eligible |","|---|---:|---|---|---|"]
    for k,v in plan["rules"].items(): text.append("| "+" | ".join(map(str,[k]+v))+" |")
    text+=["## Inputs and scope",
        " / ".join(s["scenarios"]),
        "Onset varies from hour 3 to 6, duration from 3 to 7 hours and severity from 0.65 to 1.35. Independent background draws inject missing readings and sensor failures, with missingness taking precedence. Missing, invalid and conflicting inputs can overlap scheduled faults. Fault trials start with elevated levels to expose permissions to revocation. A release is a prescribed gradual rise, not a hydraulic routing model.",
        "Synthetic state inputs use illustrative 75.0 and 75.5 m bins, rapid-rise and rainfall conditions and the existing state persistence sampler. This isolates authorization downstream of risk classification. The full original exercise is replayed separately. Traffic faults inject route summaries, with a duplicate represented as unknown. Groq failure is an advisory status fixture. Transport, segment matching and HTTP recovery belong to separate integration tests.",
        "The invalid high-trust case injects negative precipitation into a provider-valid record so downstream numeric checks can disagree with trust. Low trust is relative to the 80-point proposal requirement and comes from a prior failed validation history plus degraded but usable weather. No scores are increased manually. For compatible comparisons, the fixture retries only an unavailable third gauge, stopping on a definite answer. Simulated agreement is not independent real verification.",
        "## Paired results",
        "| Approach | Correct / total | Accuracy (95% interval) | Macro precision | Macro recall | Macro F1 | False authorization | False restriction |",
        "|---|---:|---|---:|---:|---:|---|---|"]
    for m in s["methods"]:
        text.append(f"| {m['method']} | {m['correct']} / {m['n']} | {pct(m['accuracy'])} ({ci(m['intervals']['accuracy'])}) | {pct(m['macro_precision'])} | {pct(m['macro_recall'])} | {pct(m['macro_f1'])} | {m['false_allows']}/{m['non_allow_n']} ({pct(m['false_authorization'])}) | {m['false_denials']}/{m['allow_n']} ({pct(m['false_restriction'])}) |")
    text += ["False authorizations are ALLOW outputs among expected non-ALLOW decisions. False restrictions are any non-ALLOW output among expected ALLOW decisions. Macro averages give four classes equal weight, with zero for undefined class precision or recall. See CONFUSION_MATRIX.csv for expected rows and issued columns and BASELINE_COMPARISON.csv for intervals on all rates.",
        f"Proposed disagreements retained for review: {s['disagreements']} across {s['discrepancies']}. The old-timestamp case can move backwards even when inside the age limit. The implemented temporal check restricts it while the reference checks age. The decision CSV preserves all outputs and marks proposed disagreements.",
        "## Event and timing estimates",
        "| Measure | Estimate | Count | Contributing runs | 95% interval |","|---|---:|---:|---:|---|"]
    for k,v in r.items():
        if k.endswith("_eligible"): continue
        text.append(f"| {k} | {show(v['mean'])} | {v['n']} | {v['clusters']} | {' to '.join(map(show,v['ci']))} |")
    text+=[f"The {r['conflict_recall']['n']} conflicting hours represent {r['episode_recall']['n']} contiguous episodes in {r['episode_recall']['clusters']} runs. Detected positives {int(r['conflict_precision']['total'])}/{r['conflict_precision']['n']}. Resolved {int(r['recheck_success']['total'])}/{r['recheck_success']['n']} attempted cycles. Both reference and detector use 5 mm by design. Perfect overlap is a boundary check, not empirical evidence of perfect sensing.",
        f"Revocation and restoration count direct ALLOW and RESTRICT changes in the reference when C previously matched, followed until the target changes or the run ends. There were {r['revocation_eligible']['n']} eligible revocations and {r['restoration_eligible']['n']} restorations. Zero hours means the same decision cycle. Transition latency is the elapsed span of qualifying samples for completed transitions. Processing p95 was {r['processing_ms']['p95']:.4f} ms per cycle for constructing and scoring evidence, state persistence and controls. It excludes network, database, rendering, oracle and baseline overhead.",
        f"Trust drop is the size of each negative agent score change. Recovery is the time to regain its previous value. {r['trust_drop']['n']-r['trust_recovery_h']['n']} drops were right-censored. Overlapping drops can share a recovery. Latency estimates condition on completion.",
        f"Intervals use {plan['bootstrap']} paired whole-run percentile resamples stratified by scenario with seed {plan['bootstrap_seed']}. Each draw preserves all hours and capabilities of a selected run. Empty denominators are omitted. Eight runs per family limit precision. Degenerate intervals at zero or one cannot rule out unseen errors.",
        "## One-factor sensitivity",
        "Threshold, freshness, tolerance and retry variants retain nominal labels. Missingness and failure variants regenerate labels for their changed observations using identical random draws. Trust deltas are points, age is hours, tolerance is mm and failure inputs are draw probabilities. Changes are isolated in memory.",
        "| Parameter | Value | A accuracy | B accuracy | C accuracy | C macro F1 | Conflict FP / FN | Resolved / attempted |","|---|---:|---:|---:|---:|---:|---|---|"]
    for v in s["sensitivity"]:
        text.append(f"| {v['parameter']} | {v['value']} | {pct(v['state_only'])} | {pct(v['state_trust'])} | {pct(v['proposed'])} | {pct(v['macro_f1'])} | {v['conflict_fp']} / {v['conflict_fn']} | {v['resolved']} / {v['attempted']} |")
    text+=["Tightening the tolerance to 2 mm created false conflicts and lowered C below both baselines. Widening it to 10 mm missed conflicts. These are sensitivity findings, not justification to adjust production thresholds.",
        "## Preservation and audit",
        f"The isolated replay covered {s['original']['scenarios']} original scenarios and {s['original']['cycles']} cycles. Exact original probe match: {s['original']['probes_match']}. Original counts: {s['original']['counts']}.",
        "EXTENDED_RESEARCH.json contains cycle-level stimuli, policy outputs, hashes, per-family results and the separate lifecycle trace. EXTENDED_RESEARCH.csv has one row per authorization target. Neither estimates population-level outcomes."]
    (ROOT/"EXTENDED_RESEARCH.md").write_text("\n\n".join(text).replace("|\n\n|","|\n|")+"\n",encoding="utf8")
