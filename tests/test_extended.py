import json
from src.extended_experiment import run, PLAN, ROOT, decisions
from src.extended_inputs import stimuli
from src.extended_metrics import grouped, matrices


def test_frozen_inputs_and_counts():
    assert list(stimuli(4,117))==list(stimuli(4,117))
    report=json.loads((ROOT/"EXTENDED_RESEARCH.json").read_text(encoding="utf8"))
    rows=run(PLAN["nominal"])
    assert len(grouped(rows))==len(PLAN["seeds"])*20
    for a,b in zip(rows,report["rows"],strict=True):
        for field in ("state","expected","state_only","state_trust","proposed","trust","detected"):
            assert a[field]==b[field]
    assert len(list(decisions(rows)))==report["decisions"]>=1000
    assert matrices(grouped(rows)).sum(0).tolist()==[m["matrix"] for m in report["methods"]]
    assert report["original"]["probes_match"]
    assert report["metrics"]["episode_recall"]["n"]<report["metrics"]["conflict_recall"]["n"]


def test_recheck_is_bounded_and_does_not_remove_initial_conflict():
    from src.extended_experiment import snapshot
    row=next(r for r in stimuli(19,117) if r["fault"])
    row.update(third_ready=2)
    def check(limit):
        return snapshot(row,dict(PLAN["nominal"],retries=limit),
                        dict(weather=[],traffic=[],river=[]),{})[3:]
    assert check(1)==(True,"UNAVAILABLE",1)
    assert check(2)==(True,"RESOLVED",2)
