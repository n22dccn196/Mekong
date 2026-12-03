# Protocol v2 — Live 2D flood mapping for the 79-station Mekong catalog

**Protocol status:** Framework defined; numeric flood-extent/depth acceptance limits are not locked. Holdout is not opened.
**Evidence date:** 2026-11-23
**Scope:** All 79 station IDs in the current preview catalog. This is a portfolio scope, not proof that all 79 sites are HYCOS gauges or belong to one hydraulic model.

## 1. Purpose and relationship to v1

Protocol v1 remains unchanged as the historical Vietnam-target point water-level forecasting protocol. It does not establish hydraulic connectivity or 2D flood-model coverage for the other catalog stations.

This v2 defines the evidence and release contract for 2D flood mapping across the 79-station catalog. The companion crosswalk is reports/MEKONG_2D_79_STATION_DOMAIN_CROSSWALK_V2_2026-11-23.csv. It preserves the current candidate groups for review but assigns no hydraulic domains or coverage polygons: **0/79 stations are assigned**. A country, river label, straight-line proximity, or Natural Earth centerline is not enough to infer a hydraulically connected domain.

The existing groups remain explicitly non-domain labels: 44 catalog-only stations, 18 upstream candidates for review, and 17 Vietnam-target candidates not selected as domains. These categories must not be used as model boundaries.

## 2. Current evidence and readiness

- The live preview has 79 unique station IDs. Current checks show point water-level forecasts only for 019803 Tan Chau and 039801 Chau Doc, from model mekong-ridge-15m-step1-144988bd250f. These are not 2D inundation forecasts, boundary-flow measurements, or flood-depth outputs.
- The checkout contains no reusable validated 2D model package, authoritative station-to-reach topology, domain polygons, local terrain/bathymetry, surveyed cross-sections, bank/levee/gate geometry, verified 2D boundary forcing, or independent georeferenced flood-extent/depth labels.
- The Natural Earth layer is a locator basemap. Its manifest says it is not suitable for station-to-reach topology, surveyed sections, observed flood extent, or modeled depth.
- Datum, timezone, quality flags, telemetry reuse terms, and derivative publication rights are not established for every station or dataset. The MRC display uses metres, but the telemetry payload has no unit field. Do not propagate a datum or 15-minute cadence to all 79 by assumption.
- No 2D model was run. No holdout observations were opened.

## 3. Domain and model-package admission

Before data are split or a model is run, each proposed domain must have:

1. An authoritative, versioned domain polygon and station-to-reach/topology crosswalk, with source, CRS, datum, and evidence for hydraulic connectivity.
2. A compatible model package, if one exists: native project files, solver/version, mesh and breaklines, roughness, initial conditions, boundary definitions, calibration record, independent validation record, known limitations, and reproducible run instructions.
3. Terrain appropriate to the purpose and its vertical datum/transformation, plus bathymetry or surveyed channel sections, banks, levees, gates, bridges, and other controlling structures where they affect flow.
4. Time-aligned upstream, downstream, and lateral boundary conditions and any required rainfall/runoff inputs, with units, timezone, cadence, source versions, gaps, quality flags, and freshness rules.
5. Independent georeferenced flood extents and/or depth observations for validation. Inputs used to calibrate a domain cannot also serve as its independent validation evidence.
6. Dataset-specific reuse, modeling, derivative, display, and redistribution terms. Operator authorization to display the current telemetry is not a data-provider license for terrain, models, or flood layers.

Prefer reuse of a compatible, independently validated model package when its domain, solver, inputs, validation evidence, and rights match. If no package passes admission, first acquire and verify all required inputs, then run one representative domain on Windows. Do not expand to other domains until that pilot reproduces and passes its pre-registered validation. The current checkout lacks the inputs, so that pilot is **NOT RUN**.

A published HEC-RAS 2D study for Dong Thap is a literature candidate, not an available local package. Its reported model/data provenance does not grant rights to provider DEM or gauge files. See the data-intake handoff.

## 4. Calibration, validation, and holdout rules

- Define domains, event IDs, data versions, input transformations, exclusions, metrics, thresholds, and software versions before accessing the locked holdout.
- Partition by independent flood events or time windows, not randomly shuffled frames. Keep all observations from a held-out event/window out of calibration and tuning. Record exact event IDs and dates in the protocol lock.
- Use calibration evidence only to estimate parameters. Use a separate independent set for validation. Keep a final holdout sealed until the protocol, thresholds, and model configuration are hashed and frozen.
- Evaluate observed water levels and boundary states with bias, MAE, RMSE, and appropriate hydrograph metrics such as R²/NSE. The R²/NSE >= 0.65 criterion reported in the Dong Thap paper is only a screening reference; it is not a universal 2D flood acceptance threshold or a release decision.
- For flood extent, report at minimum intersection-over-union, precision, recall/F1, area bias, and boundary-distance error against independent georeferenced labels. **Numeric acceptance limits remain NOT_LOCKED** because no local independent labels, uncertainty characterization, or user-approved operational tolerance is available.
- For depth, report bias, MAE/RMSE, spatial coverage, and errors stratified by depth range against independent depth labels. **Numeric acceptance limits remain NOT_LOCKED** for the same reason.
- Report results by domain, event, lead time, station/area coverage, and missing-data condition. Do not combine domains into one score that hides a failed area.
- Holdout status remains **NOT_OPENED** until independent labels and all numeric criteria are locked.

National flood-hazard guidance calls for study-specific tolerances and independent validation; it does not provide one universal tolerance suitable for this project. Solver convergence tolerances are numerical stability settings, not evidence of predictive accuracy.

## 5. Operational release gate

Do not replace the public service until every condition below passes with retained evidence:

1. Desktop and mobile browser acceptance of the private preview, including 79 unique station IDs, history views, threshold displays, and clear separation between observations, point forecasts, and 2D flood outputs.
2. Every in-scope station is linked by evidence to an admitted hydraulic domain and coverage polygon; no unresolved station is silently omitted.
3. A live 2D forecast is validated against independent observations for the full declared scope and has a lead time of at least 6 hours.
4. The 2D result is produced within 30 minutes of receipt of the newest complete, valid input set. Measure the clock from receipt of all required valid inputs, not from an arbitrary collector start.
5. Rights and attribution permit the exact displayed and redistributed derivatives.
6. The run is reproducible, its data/model/protocol hashes are retained, and failure/freshness behavior is reviewed.

Current gate: **HOLD**. Browser visual acceptance is blocked pending the user check. Full-scope live 2D validation is blocked by missing domains, model/inputs, independent labels, rights, and locked numeric limits. The public route and gh-pages were left unchanged.

## 6. Evidence sources checked

- MRC Data Portal terms: https://portal.mrcmekong.org/about/terms-of-service
- MRC monitoring: https://monitoring.mrcmekong.org/
- MRC PMFM station datum notes: https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/
- MRC 2023 Atlas: https://www.mrcmekong.org/?document_id=01YJPZCU7ZJ37EC6C2WZFKHKOWAK4T7ZN7&download_document=1&name=The-Mekong-Atlas-2023-%28Lower-Mekong-Basin-Atlas-2023%29.pdf
- Dong Thap HEC-RAS 2D paper, DOI 10.3390/w12010071: https://www.mdpi.com/2073-4441/12/1/71
- Federal flood-hazard delineation procedures: https://prod-natural-resources.azure.cloud.nrcan-rncan.gc.ca/science-data/science-research/natural-hazards/flood-mapping/federal-hydrologic-hydraulic-procedures-flood-hazard-delineation
- HEC-RAS 2D floodway example: https://www.hec.usace.army.mil/confluence/rasdocs/hgt/latest/tutorials/2d-unsteady-flow/floodway-encroachment-analysis-2d
- Copernicus DEM collection: https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM
- Natural Earth terms: https://www.naturalearthdata.com/about/terms-of-use/
