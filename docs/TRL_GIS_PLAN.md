# Trade Licences on the map: GIS plan

Status: **all five phases, G1 to G5, are built** (10 Dec 2026).

Where G1 differs from the plan below:
- Position order: inspector GPS, officer pin, applicant pin, Property Tax plot, then a sample position or the ward centre.
- Demo trades with no property get sample positions along roads, marked approximate.
- Earlier positions are kept in the Trade Licence audit log, not in a history table.

Where G2 differs from the plan below:
- Property Tax shops with no licence show as part of the suspects layer, which already reads Property Tax.
- A drawn drive joins this month's drive; once that is sent, the extra visits go straight to the inspectors.
- The nearest-next route is left to G5's day plan.

Where G5 differs from the plan below:
- The proof of each visit is kept in its own table (`trl_visit_proofs`), because no columns are added to existing tables.
- A shop with only a rough position cannot prove a visit: a phone inside its ward gives it its first position.
- A report with no position is kept and shows to the supervisor as such; no reason is asked.
- The day plan takes overdue visits first, then those nearest to them, up to `inspection.visitsPerDay` (12).

Where G4 differs from the plan below:
- Zone outlines and spot positions have their own tables (`trl_zone_shapes`, `trl_spot_places`), not `gis_features`.
- The licensing officer, as the committee's secretary, draws and imports (`vending.manage`).
- The demo zones have sample outlines along their roads, marked approximate; they never suggest a fine.
- A vendor away from their zone is noted on the warning, fine or seizure; no separate case is opened.
- Food trucks and night markets have their licensed place on the map; moving routes are not built.

Where G3 differs from the plan below:
- Imports take GeoJSON and KML. Zipped shapefiles are not read: save them as GeoJSON in QGIS first.
- OpenStreetMap is not fetched by the app; load an extract as a file, and it is kept as approximate.
- The typed width is never replaced by the map's on its own: a different fee band sends the application to the desk, and the
  measured width decides.
- Distance rules are supported (`nearPlace`) but none is set.

## 1. What we decided

| Question | Decision |
|---|---|
| Where trades show on a map | On the shared **City Map** as Trade Licence layers, plus **small maps inside Trade Licence screens** (applying, a licence's record, an inspection visit). No separate map page. |
| Where a shop's location comes from | Its **Property Tax plot** (UPIN), so it is placed automatically. The **inspector's phone GPS** at the visit corrects it. Stalls and vendors with no property get a **dropped pin**. |
| First map jobs | All four: **find unlicensed and expired trades**, **check road width and land use** when someone applies, **vending zones and spots**, **planned and proven inspections**. |
| City data | **Not known yet.** Start with OpenStreetMap and the rough outlines the app already draws, and build an **import step** so the city's real data replaces them when it arrives. |

## 2. What exists today

- **City Map** (`app/api/v1/gis/`, `modules/gis/`, MapLibre): one map that modules publish layers to.
  - Adding a layer means one `LayerDef` in `registry.py` plus a provider function. No new screen or endpoint is needed.
  - It already has identify (click a point), ward summary, quick views, search, basemaps and an import step for surveyed shapes.
  - Shapes are stored in `gis_geometries` (GeoJSON polygons for zones, wards, localities, parcels and footprints, each with a bounding box). They can move to PostGIS later.
  - `app/core/geo.py` has distance, point-in-polygon, centroid and bounding-box helpers. Shapely is not installed and is not needed for this plan.
  - `gis/context.py` only builds Property Tax and Water contexts, so the map knows nothing about trades yet.
- **Trade Licences already holds most of the location facts:**
  - Every establishment and application has `ward_id`, `road_name`, `road_width_ft` (typed by the applicant) and `ptx_property_id` / `property_upin`.
  - Inspections store `latitude`, `longitude`, `distance_m` from the property, and `photos_json`.
  - Suspects and signals (unlicensed trades) carry the ward and UPIN.
  - Vending zones (`trl_vend_zones`) have a ward but **no shape**, and spots are only numbers.
- **Telangana fees depend on road width.** The 2020 trade licence rules set bands for roads up to 20 ft, up to 30 ft and over 30 ft. Today the applicant types the width, which is where fees leak.
- **Fire NOC (Dhruv)** draws its own Leaflet map with hydrants written into the code. It should publish to the City Map instead (section 7).

## 3. Rules every phase follows

- **No new columns on existing tables.** Only new tables (the local database rebuilds when a column is added).
- **Nothing hardcoded:**
  - Distances, the visit radius, road-width tolerance, land-use rules and no-vending buffers are Trade Licence settings.
  - City layers such as roads, land use, zones, spots and hydrants are data.
- **Every location says where it came from** and how sure it is. Approximate locations are drawn dashed or faded and **never block** an application: they can only send it to the desk.
- **Every query filters by city.** Layers are cut to the map view (bounding box) and clustered when zoomed out.
- **Figures on the map add up to the Trade Licence reports.** Tests check that ward counts on the map equal the oversight report.
- **Citizens see only their own trades.** The public "Check a licence" page shows the ward and road, never a pin, unless the city decides otherwise.

## 4. The location of a trade

New table `trl_places`, one row per thing on the map:

- **What it points at:** `ref_kind` + `ref_id`, one of establishment, application, suspect, vendor, vending spot or inspection.
- **Where:** `lat`, `lng`.
- **Source:** `PARCEL`, `INSPECTOR_GPS`, `APPLICANT_PIN`, `OFFICER_PIN` or `WARD_CENTRE`.
- **How sure:** `accuracy_m`.
- **Who and when:** `set_by`, `set_at`, plus a history of earlier positions.

One function, `place_of(record)`, returns the best position available. The first match in this order wins:

1. A confirmed inspector GPS fix within the visit radius
2. An officer's or applicant's pin
3. The Property Tax parcel's centre (from `gis_geometries` PARCEL, else the property's own point)
4. The ward's centre, marked **approximate**

This one function feeds every layer, the identify cards, drives and the small maps.

## 5. Phases

Recommended order: G1, then G2 and G5 (they improve each other), then G4, then G3.

G3's checks can ship on OpenStreetMap data, but they only **flag** mismatches until the city's roads and land use arrive.

### G1. Every trade on the City Map (foundation)

**Backend**
- `gis/context.py` adds a Trade Licence context.
- New Trade Licence permissions: `map.view` (see the trade layers) and `map.edit` (move a pin, draw zones and spots). Both get labels in the Roles matrix.
- New layers in `registry.py`, group "Trade Licences":

  | Layer | Who sees it | What it shows |
  |---|---|---|
  | `trl-trades` | Staff | Licensed shops, coloured by state: in force, renewal due or in grace, not renewed, suspended or cancelled. Clustered. |
  | `trl-suspects` | Staff | Suspected unlicensed trades with a likely score, sized by the number of signals. |
  | `trl-applications` | Staff | Applications at the desk or awaiting inspection. |
  | `trl-ward-share` | Staff | Wards shaded by licensed share, reusing `oversight.ward_rows`, so it matches the report exactly. |
  | `my-licences` | The trader | Their own shops. |

- A quick view "Trade licences" (wards, trades, suspects).
- Identify card for a shop: licence number, trade, owner, status, valid until, and an **Open record** link. A property's card lists "Trades on this property".
- Ward summary gains trade figures.
- City Map search finds licence numbers, trade names and GST numbers.

**Frontend**
- A shared small-map component (`shared/ui/pj-mini-map`) on the same map engine: read-only or pick-a-point, with a dashed ring when the location is approximate.
- The Trade Licence record panel gets an "On the map" block and an **Open in City Map** link.

**Done when** every establishment in the demo city shows on the map, and ward counts equal the Reports page.

### G2. Find unlicensed and expired trades

- A **gaps view** layering not-renewed licences, suspects, and Property Tax properties used commercially with no licence (already a signal source).
- **Draw a drive:** an officer picks wards or draws an area on the map. The app creates a `TrlDrive` with every not-renewed licence and suspect inside it, which opens as today's list and route.
- **Lost fees by ward:** wards shaded by unpaid fees, for the Commissioner home.
- **Near me** for inspectors on a phone: the nearest due licences and suspects within a set distance (setting, default 500 m).

### G5. Planned and proven site visits

- **Day plan:** an inspector's visits ordered into a short route (nearest-next on straight-line distance), with a link that opens directions in the phone's map app. Real road routing (OSRM) can come later if needed.
- **Proof of visit:**
  - Check-in reads phone GPS and compares it with the shop's location. Within the visit radius (setting, default 75 m) the visit counts as on site.
  - Outside it, the inspector must give a reason, and the supervisor sees a flag.
  - Photos carry their time and position (the fields already exist in `trl_inspections`).
- **Locations learn:** the first on-site visit with good GPS accuracy becomes the shop's location (`INSPECTOR_GPS`). Later visits that disagree by more than the radius ask the inspector "Move the shop here?"
- **Supervisor map:** today's visits as points, each joined to its shop by a line, with far-off visits marked.

### G4. Vending zones and spots

- The Town Vending Committee's **zones are drawn on the map**, or imported, and linked to `trl_vend_zones` (free, restricted, no-vending). **No-vending areas** are polygons too.
- **Spots** are numbered points or small boxes inside a zone. Each shows its holder (certificate of vending) or "vacant". The lottery can offer only vacant spots.
- **Enforcement:** a vendor reported outside their zone opens a case at that point (TRL-T26). The field officer sees the nearest zone and its rules.
- **Food trucks and night markets:** allowed places and hours as data. Moving routes are a later step.

### G3. Road width and land use when applying

The geometry store gains a generic table for city layers, `gis_features`. Each row has a layer code, a GeoJSON line or polygon, a properties JSON, a bounding box, a source and an approximate flag. **Roads, land use, vending zones and spots, and hydrants** all live there, alongside today's `gis_geometries`, which stays as it is.

**Road width**
- When an applicant picks their property, the app finds the road the plot fronts: the nearest road line within a set distance of the plot.
- It proposes the road's name and width, so the fee band follows from the map.
- If the typed width falls in a different band, the application goes to the desk with a plain reason, for example "The map shows this road as 40 ft; you said 18 ft."
- The inspector measures and records the width at the visit. The measured width wins for the fee, and the gap is reported to Town Planning.
- OpenStreetMap roads, with widths estimated from the road type, are marked approximate and only ever flag, never change the fee.

**Land use**
- The premises' point is matched to a land-use zone (residential, commercial, mixed use, industrial and so on) and to **notified commercial or mixed-use streets**.
- The existing requirements rule engine gains two `when` keys, `landUse` and `onNotifiedStreet`. The city's rules then decide, as data, which trades are blocked, sent to the desk or allowed in each zone.

**Distance rules (optional, data only)**
- A rule kind such as "no liquor, meat or hazardous trade within X m of a school, hospital or place of worship", using a points-of-interest layer.
- It stays off until the city gives both the rule and the list of places.

**Import**
- The City Map's import step accepts GeoJSON (and KML or zipped shapefile, converted to GeoJSON) for roads, land use, zones, spots and hydrants.
- Each import shows how many features were added or replaced. An imported feature always beats an approximate one.

## 6. Data we need from GWMC (send this list)

1. **Road network** with official right-of-way widths: from Town Planning, the master plan or the AMRUT GIS master plan.
2. **Master plan land use**, and the list of notified commercial or mixed-use streets.
3. **Surveyed property parcels and building footprints**, if a drone or GIS survey exists. Property Tax would use them too.
4. The Town Vending Committee's **vending plan**: zones, spots and no-vending areas.
5. Any **distance rules** for trades (near schools, hospitals, places of worship), with the list of those places.
6. **Fire hydrant locations** (for Fire NOC).
7. Preferred **base map**: OpenStreetMap, ISRO Bhuvan, or the state's own.

Until these arrive, everything above runs on OpenStreetMap and the rough outlines, clearly marked as approximate.

## 7. Fire NOC follow-ups (for Dhruv)

These came out of checking his module after the merge on 10 Dec 2026:

1. **Hydrants are written into the code** (eight Warangal places in `DEFAULT_SETTINGS`). This breaks the no-hardcoding rule: move them to seed data now, and to a `gis_features` layer with G3.
2. **Map:** publish Fire NOC risk and hydrant layers to the City Map registry instead of a separate Leaflet map.
3. **Link to Trade Licences (TRL-T16):** Fire NOC applications carry no property number, so Trade Licences cannot check a Fire NOC automatically. Fix: add a property UPIN to Fire NOC, then the trade application can offer the certificate on the same property, or within a set distance.
4. **Permissions:** Fire NOC checks a fixed set of role names, while other modules use component permissions (for example `FNC-N08:APPROVE`). One person can also schedule, inspect and issue the same NOC, with no second check.
5. **Money:**
   - Fees are floats where other modules use exact decimals.
   - Paying is a stand-in that posts nothing to Finance and creates no receipt.
6. **Catalogue mismatch:** the seeded catalogue still lists three Fire NOC components (N01 to N03), while the code uses N02 to N17.
7. **Tests:** Fire NOC has no tests.
8. **City context:** lists filter by city but ignore the saved sub-tenant.

## 8. Testing

- Location order: GPS beats pin, pin beats parcel, parcel beats ward centre. Approximate locations never block.
- Map layer counts equal the oversight report, ward by ward.
- Road lookup picks the fronting road. A width-band mismatch sends the application to the desk; an approximate road only flags.
- Land-use rules block or send to the desk as the settings say.
- Visit radius: on-site, off-site with a reason, and a location that learns from the first good visit.
- A drawn drive includes exactly the records inside the area.
- One city cannot see another city's trades, and a trader sees only their own.
- Browser check of the City Map and small maps at laptop width.
