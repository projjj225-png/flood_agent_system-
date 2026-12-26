"""Read-only NWDP station and whole-resource audit."""
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from src.river_service import RiverEvidenceService
from src.river_sources import CkanClient, fetch_live_snapshot
from src.cwc_adapter import convert_timestamp, parse_utc_offset
from src.river_monitoring_agent import load_observations, apply_quality_control


def report():
    service = RiverEvidenceService.from_file()
    cfg = service.config
    live, station = cfg["live"], cfg["station"]
    zone = parse_utc_offset(station["timestamp_utc_offset"])
    client = CkanClient(live["api_base_url"], live["allowed_hosts"])
    ids, names = set(), Counter()
    latest = None
    total = None
    pages = 0
    while total is None or len(ids) < total:
        page, retrieved, _ = client.call("datastore_search", dict(
            resource_id=live["resource_id"], limit=4000, offset=len(ids), sort="_id asc",
            fields="_id,Station,Latitude,Longitude,Data Acquisition Time"))
        block = page["result"]
        if not block["records"] or total not in (None, block["total"]) or block["total"]>500000:
            raise ValueError("Incomplete dataset scan")
        total = block["total"]
        pages += 1
        for row in block["records"]:
            if row["_id"] in ids:
                raise ValueError("Overlapping pages")
            ids.add(row["_id"])
            stamp = convert_timestamp(row[live["time_field"]], zone)
            if stamp and (not latest or stamp > latest):
                latest = stamp
            try:
                if all(abs(float(row[k.title()])-station[k])<=live["coordinate_tolerance_deg"]
                       for k in ("latitude","longitude")):
                    names[row["Station"]] += 1
            except (ValueError,TypeError):
                continue
    snap = fetch_live_snapshot(live,station,service.resolve_path("outputs/live"))
    v = snap["verification"]
    raw = load_observations(snap["snapshot_path"])
    accepted, rejected, quality = apply_quality_control(raw["observations"], service.qc[station["station_id"]])
    issues = {r["observed_at"]:r["qc_code"] for r in rejected}
    last = [[r["observed_at"].astimezone(zone).isoformat(),r["river_level_m"],
             issues.get(r["observed_at"],"ACCEPTED")] for r in raw["observations"][-20:]]
    now = snap["retrieved_at"].astimezone(zone)
    age = (now-accepted[-1]["observed_at"]).total_seconds()/3600 if accepted else None
    return dict(resource=live["resource_id"],dataset_latest=latest,rows=len(ids),pages=pages,
                coordinate_matches=names,station_metadata=v["status"],failed_checks=v["failed_checks"],
                resource_modified=v["resource"]["last_modified"],station_pages=len(snap["raw_paths"])-1,
                station_latest=datetime.fromisoformat(v["latest_record_observed_at"]).astimezone(zone).isoformat(),
                retrieved=now.isoformat(),age_hours=round(age,3) if age is not None else None,
                latest_20=last,parse_issues=Counter(issue["code"] for _,issue in raw["row_issues"]),
                stats=raw["stats"],valid=len(accepted),rejected=v["records_received"]-len(accepted),
                rejection_counts={k:n for k,n in quality.items() if k.startswith("rejected")},
                latest_valid_20=[[r["observed_at"].astimezone(zone).isoformat(),r["river_level_m"]] for r in accepted[-20:]],
                reason="No usable data" if age is None else "No newer QC-accepted station samples in provider response"
                if age>cfg["max_age_hours"] else "Within freshness window")


if __name__=="__main__":
    result = json.dumps(report(),indent=2)
    print(result)
    (Path(__file__).resolve().parents[1]/"NWDP_REPORT.json").write_text(result+"\n",encoding="utf8")
