"""One-off operator diagnostic. Uses two Routing calls and the cached traffic feed."""
import json
from pathlib import Path
import requests
from src.tomtom import credential, cached_feed, load_config
from src.traffic_agent import distance_to_polyline_m

def main():
    key=credential()
    if not key:
        raise SystemExit("Missing credentials")
    cfg=load_config()
    specs={s["id"]:(s["latitude"],s["longitude"]) for s in cfg["segments"]}
    data=cached_feed()
    rows=data["segments"]
    routes={}
    for route in cfg["routes"]:
        ids=route["segments"]
        waypoints=":".join(f"{specs[i][0]},{specs[i][1]}" for i in ids)
        url=f"https://api.tomtom.com/routing/1/calculateRoute/{waypoints}/json"
        try:
            response=requests.get(url,params={"key":key,"traffic":"false","routeRepresentation":"polyline"},
                                  timeout=20,allow_redirects=False)
            if response.status_code!=200:
                print(route["id"],response.status_code)
                if response.status_code in (401,403,429): break
                continue
            legs=response.json()["routes"][0]["legs"]
            line=[(float(p["latitude"]),float(p["longitude"])) for leg in legs for p in leg["points"]]
            offsets={i:round(distance_to_polyline_m(*specs[i],line),1) for i in ids}
            routes[route["id"]]=dict(waypoint_offset_m=offsets,geometry=line)
            print(route["id"],offsets)
        except Exception as error:
            print("Routing unavailable",type(error).__name__)
    print(data["retrieved_at"],data["provider_status"],data["incidents"]["status"])
    out={"retrieved_at":data["retrieved_at"],"coordinate_order":"latitude,longitude","routes":routes,"points":{}}
    for i,s in rows.items():
        out["points"][i]={k:s.get(k) for k in ("name","requested_point","geometry","openlr","current_speed_kmph",
            "free_flow_speed_kmph","current_travel_time_s","confidence","road_closure","duplicate_of","returned_road","usable_flow")}
        print(i,len(s["geometry"]),bool(s.get("openlr")),s["duplicate_of"],s["usable_flow"])
    encoded=json.dumps(out,allow_nan=False)
    if key in encoded: raise SystemExit("Unexpected provider echo")
    Path("outputs/traffic_geometry.json").write_text(encoded,encoding="utf8")

if __name__=="__main__":
    main()
