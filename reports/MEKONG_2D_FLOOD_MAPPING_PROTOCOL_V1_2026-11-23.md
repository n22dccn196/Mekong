# Mekong 2D Flood Mapping Protocol v1

**Protocol date:** 2026-11-23
**Method status:** METHOD_FROZEN
**Domain status:** NOT_SELECTED
**Acceptance thresholds:** NOT_LOCKED
**Validation set:** NOT_OPENED
**Live 2D status:** BLOCKED

## 1. Scope and output classes

This protocol covers research flood modelling inside the Vietnamese portion of the Mekong Basin. It does not turn an MRC bulletin or an MRC map into a Mekong Signals prediction.

Keep these outputs separate:

1. **Official MRC map or bulletin:** display a source link until the rights for the exact map layer and its derivative use are documented.
2. **Observed inundation extent:** publish only a georeferenced, dated observation with its method, CRS, resolution, and source rights. This is an observation, not a model output.
3. **Mekong Signals modeled depth/extent:** label as research output; publish only after the gates in this protocol pass.

No flood-depth, flood-extent, exceedance-probability, or warning output is authorized by this protocol alone.

## 2. Domain selection gate

Select one region only after an inventory demonstrates the highest completeness among candidate Vietnamese Mekong regions. Candidate regions may include the Long Xuyen area (previous project collection priority) and other Vietnamese Mekong reaches. A station coordinate, river-name string, or country label does not define a hydraulic domain.

For each candidate, require and record:

- A versioned, licensed terrain surface with CRS, vertical reference, resolution, acquisition date, and known limitations.
- Channel bathymetry or surveyed cross-sections tied to the same vertical reference.
- River-bank, floodplain, levee, road-embankment, sluice, gate, and other flow-control geometry.
- Upstream, lateral, and downstream boundary observations or forecasts, with timezone, cadence, datum, and lead-time availability.
- A station-to-reach mapping supported by an authoritative network/topology source.
- Dated independent flood-extent labels and, where depth is evaluated, independent water-depth/elevation observations.
- Documented data rights for model use, derivative outputs, internal preview, and public display.

Create and hash a domain manifest containing polygon geometry, input file hashes, coordinate references, station mappings, and missing items. Do not set a domain ID or coverage polygon while those inputs are absent.

## 3. Source and rights rules

- MRC Data Portal account access is not a reuse license. Review each dataset’s own access and terms. The portal terms state that datasets have separate price categories and account obligations.
- MRC Atlas 2023 and MRC flood reports are useful official references. The Atlas includes a historical 2000 inundation map and a 100-year flood-hazard map. Its publication notice limits commercial distribution/re-sale; keep it link-only until the exact proposed use is approved.
- MRC’s 2023 annual hydrology/flood report describes a wet-season flood-extent product made from Sentinel-1. No matching georeferenced raster or its dataset-level reuse terms are present in this checkout.
- Copernicus DEM GLO-30 is a possible licensed land-surface input, subject to its license and required attribution. It is a digital surface model that includes vegetation and structures; it is not channel bathymetry or a surveyed lowland terrain model.
- USGS SRTM 1 arc-second is listed as public domain. It is a broad land-surface candidate, not a substitute for channel surveys or event validation.
- HEC-RAS is a possible native Windows model. Do not install or run it until a domain, required inputs, and acceptance plan exist. The official HEC-RAS 2D workflow requires terrain, roughness, domain boundaries, breaklines/structures, and boundary/initial conditions.

## 4. Data partition and validation protocol

Do not open a validation event for calibration or model selection.

1. Freeze source versions, licences, station/topology mapping, CRS, vertical datum, units, mesh strategy, and output resolution.
2. Group samples by complete flood event and hydrologic season. Keep an event entirely in one split; do not randomly split adjacent timesteps or neighboring pixels.
3. Order events chronologically. Use the earliest 60% for calibration, the next 20% for validation/model selection, and the latest 20% as a sealed event-level holdout. Record the event IDs and manifest hash before scoring.
4. If the available event count cannot support all three independent groups, report NOT_ENOUGH_INDEPENDENT_EVENTS; do not make a public skill claim.
5. Score on the same region, event, issue time, lead time, and valid pixels for every model. Compare a hydrologic persistence baseline and the selected 1D/2D or 2D model. Include a spatial-ML depth model only when independent depth labels exist.
6. Publish metric definitions, exclusions, missing-pixel handling, and operational pass thresholds before the holdout is opened. Threshold values must be agreed against the intended Vietnamese operational use; no threshold values were supplied or inferred in this version.

Report water-level MAE/RMSE/bias and peak-time error; inundation precision/recall/F1 and intersection-over-union; area bias; depth MAE/RMSE; and event lead time. Report event counts, not only pooled pixels. Include mesh/time-step sensitivity and model run time. Do not show probabilities or 80%/95% bands without separate calibration and holdout evidence.

## 5. Runtime acceptance gate

Before any live layer is enabled:

- Forecast the whole selected domain for at least 6 hours.
- Publish within 30 minutes after the complete, valid input set arrives.
- Record input measurement time, receipt time, issue time, valid time, source/version, domain polygon, and model/data versions.
- Demonstrate multiple real input/update cycles and a controlled missing/stale-input case. Suppress the research layer when required inputs are stale, incomplete, or outside the validated domain.
- Keep official MRC products, observed extents, and modeled flood depth separately styled and labeled.

## 6. Current application

No local geospatial file was found in the checked project formats. No HEC-RAS executable was found in the checked Windows installation paths. Current telemetry and station coordinates do not supply terrain, bathymetry, hydraulic boundaries, structures, or independent depth labels.

Therefore no candidate region is eligible today. Long Xuyen remains a collection priority, not a selected or validated hydraulic domain. The protocol method is frozen, but numeric pass thresholds, the region manifest, calibration, validation, holdout, runtime SLA, and live map are NOT_LOCKED, NOT_RUN, or BLOCKED as stated above.

## 7. Parallel implementation paths and source evidence

### 7.1 Official MRC map layers

- Keep MRC maps and bulletins as source links until rights for the exact layer, its derivative use, and the intended public display are documented.
- The MRC Data Portal terms state that each dataset has its own price category and account obligations. Portal login alone does not establish permission to redistribute a dataset or derived map: https://portal.mrcmekong.org/about/terms-of-service
- Official Mekong Atlas publication page: https://www.mrcmekong.org/publications/the-mekong-atlas-2023-lower-mekong-basin-atlas-2023/
- Do not copy atlas figures into a product until the applicable publication terms are checked for the planned use.

### 7.2 Observed inundation

- The MRC Annual Mekong Hydrology, Flood and Drought Report 2023 describes a wet-season flood-extent product derived from Sentinel-1. The public report is evidence that an official observation product exists, not a locally available georeferenced validation raster: https://www.mrcmekong.org/publications/annual-mekong-hydrology-flood-and-drought-report-2023-2/
- The report copyright page permits reproduction for educational or non-profit purposes with acknowledgement and notification, and requires written permission for sale or any other commercial purpose. Apply that condition to this report; do not assume it grants rights to the underlying geospatial layer or to other MRC datasets.
- No dated raster/vector, CRS, resolution, per-pixel quality mask, or dataset-level use terms for an independent event label are present in this checkout. Keep the map link-only and mark validation labels BLOCKED.

### 7.3 Hydraulic model

- HEC-RAS is the preferred candidate for a native Windows hydraulic benchmark after a domain and inputs are approved. The official download page currently lists HEC-RAS 7.0.2 for Windows 10/11: https://www.hec.usace.army.mil/software/hec-ras/download.aspx
- HEC-RAS 2D requires a terrain model and mapped geometry/boundaries; the official workflow also requires flow boundary inputs and model settings. See https://www.hec.usace.army.mil/confluence/rasdocs/r2dum/6.0/development-of-a-2d-or-combined-1d-2d-model/creating-hydraulic-property-tables-for-2d-flow-areas and https://www.hec.usace.army.mil/confluence/rasdocs/hgt/latest/tutorials/2d-unsteady-flow/2d-model-development-and-refinement
- HEC-RAS is not installed and no model was run because the domain, terrain, surveyed channel, structures, boundaries, and independent validation are absent. Do not use station stage forecasts as a substitute for a hydraulically complete boundary set.

### 7.4 Spatial machine-learning depth

- Keep this as a separate research path. It remains BLOCKED until dated, georeferenced, independent water-depth labels with a known vertical reference and reuse rights are available.
- If that gate passes, compare spatial ML against persistence and the hydraulic model on the same domain, events, issue times, lead times, and valid pixels. Do not treat satellite wet/dry extent as water-depth truth.

All four product classes remain distinct in the preview: official MRC layers, observed flood extent, physics-based modeled extent/depth, and spatial-ML modeled depth. The only area priority recorded today is Long Xuyen data acquisition; no hydraulic region has been selected.
