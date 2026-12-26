# Upper Anicut traffic verification
24 December 2026, 21:39:12 IST

Seven flow responses provided six independent measurements. NH81_JEEYAPURAM_EAST and NH81_KUDAMURUTI returned the same ordered 335 vertices, 24,602 m line and OpenLR location reference. The second observation was excluded from independent claims. OpenLR identifies a location. TomTom did not supply a separate persistent road segment ID.

## Coverage and restrictions

TomTom Routing calculated two car routes via the existing ordered waypoints. Waypoint offsets were 1.1 to 8.0 m. This tests whether the configured corridors can be routed through those points, without independently certifying road names, continuous coverage or passability. All flow lines passed the configured 100 m distance check. No coordinate changes were justified.

- EVAC_PRIMARY_NH81 - UNKNOWN, 3/4 usable independent points. Insufficient independent evidence.
- EVAC_ALTERNATE_INLAND - FREE_FLOW, 5/5 usable independent points. Lowest provider confidence 100.00%.

Traffic trust 76.87/100. Provider confidence is distinct from evidence trust. Flow cannot establish evacuation safety.

- monitor - ALLOW
- assess routes - RESTRICT
- infrastructure review - RESTRICT
- Route verification - ESCALATE

Incident Details returned 6 area reports. 0 were within the configured probe radius. Flow closure flags apply only to the matched stretches.

## Probe results

[Full flow and routing geometries](traffic_geometry.json) use latitude, longitude order. [GeoJSON map layers](traffic_geometry.geojson) use longitude, latitude. Times refer to matched provider segments and must not be added across overlapping lines. Offsets measure the requested point to the provider polyline, not a surveyed road centreline.

### NH 81 (Old NH 67) between Mukkombu junction and Jeeyapuram

- NH81_MUKKOMBU_JEEYAPURAM  /  requested 10.87623, 78.59964
- Flow offset 1.5 m  /  routing offset EVAC_PRIMARY_NH81 1.1 m, EVAC_ALTERNATE_INLAND 1.1 m
- 212 vertices from [10.889731100670561, 78.54576853535735] to [10.833988090987788, 78.69137359286924]  /  17,798 m
- OpenLR `Czfa0ge+awsq8S/D8tcLKj4JHvdiCxs=`
- 47 km/h current  /  47 km/h free flow  /  0.0% reduction  /  1363 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

### NH 81 (Old NH 67) riverside stretch east of Jeeyapuram

- NH81_JEEYAPURAM_EAST  /  requested 10.8728, 78.62586
- Flow offset 1.3 m  /  routing offset EVAC_PRIMARY_NH81 1.1 m
- 335 vertices from [10.833988090987788, 78.69137359286924] to [10.901554238139829, 78.48626238724364]  /  24,602 m
- OpenLR `Czf1VAe0RQs7+dG9EjsLOqreJAgqCwo=`
- 50 km/h current  /  50 km/h free flow  /  0.0% reduction  /  1771 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

### NH 81 (Old NH 67) riverside stretch near Kudamuruti, approaching Woraiyur

- NH81_KUDAMURUTI  /  requested 10.85807, 78.66532
- Flow offset 1.8 m  /  routing offset EVAC_PRIMARY_NH81 1.6 m
- 335 vertices from [10.833988090987788, 78.69137359286924] to [10.901554238139829, 78.48626238724364]  /  24,602 m
- OpenLR `Czf1VAe0RQs7+dG9EjsLOqreJAgqCwo=`
- 50 km/h current  /  50 km/h free flow  /  0.0% reduction  /  1771 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  duplicate of NH81_JEEYAPURAM_EAST

### Trichy-Kulumani-Jeeyapuram Road (MDR 461) south of Jeeyapuram

- MDR461_KULUMANI  /  requested 10.85866, 78.60677
- Flow offset 2.7 m  /  routing offset EVAC_ALTERNATE_INLAND 3.1 m
- 145 vertices from [10.844345471376657, 78.59579173349681] to [10.874741556947852, 78.60513789081136]  /  4,238 m
- OpenLR `Czfj7ge2JyODSAOmC+AjDw==`
- 35 km/h current  /  35 km/h free flow  /  0.0% reduction  /  435 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

### Vayalur Road (MDR 461) at Somarasampettai

- VAYALUR_RD_SOMARASAMPETTAI  /  requested 10.81835, 78.62688
- Flow offset 7.1 m  /  routing offset EVAC_ALTERNATE_INLAND 8.0 m
- 535 vertices from [10.889731100670561, 78.54576853535735] to [10.815154988688818, 78.67766482259094]  /  19,126 m
- OpenLR `Czfa0ge+ayOS/yVJ4lEbZUYOPQCNGxY=`
- 33 km/h current  /  33 km/h free flow  /  0.0% reduction  /  2086 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

### Salai Road, Woraiyur

- WORAIYUR_SALAI_ROAD  /  requested 10.82739, 78.67948
- Flow offset 6.5 m  /  routing offset EVAC_ALTERNATE_INLAND 3.5 m
- 29 vertices from [10.82765138368699, 78.67421818400601] to [10.827045211016427, 78.68584287787922]  /  1,271 m
- OpenLR `CzfyNQezHiOIFQSL/8MjGA==`
- 23 km/h current  /  23 km/h free flow  /  0.0% reduction  /  199 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

### Chennai-Trichy-Dindigul Road (Old NH 45) near Chathiram bus stand

- CHATHIRAM_CITY_ENTRY  /  requested 10.82853, 78.69293
- Flow offset 0.8 m  /  routing offset EVAC_PRIMARY_NH81 1.1 m, EVAC_ALTERNATE_INLAND 1.1 m
- 24 vertices from [10.826595952549752, 78.6930057170552] to [10.830266482335503, 78.69315323855102]  /  423 m
- OpenLR `Czf1oAey7AokBwAPAW8LEQ==`
- 29 km/h current  /  29 km/h free flow  /  0.0% reduction  /  52 s travel time
- FREE_FLOW  /  provider confidence 1.0  /  closure flag False  /  independent

Source - TomTom [Traffic Flow](https://developer.tomtom.com/traffic-api/documentation/traffic-flow/flow-segment-data), [Incident Details](https://developer.tomtom.com/traffic-api/documentation/traffic-incidents/incident-details) and [Calculate Route](https://developer.tomtom.com/routing-api/documentation/tomtom-maps/calculate-route). Configured road points from OpenStreetMap contributors.