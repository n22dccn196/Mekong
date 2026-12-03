# 2D data-intake handoff — 79-station Mekong catalog

**Evidence date:** 2026-11-23
**Decision:** No source request was sent. No 2D input package is present in the checked Windows checkout/downloads. Keep files on the Windows host under:

D:/CodexProjects/MekongMLOps/artifacts/mrc/2d_inputs/incoming/<source-or-package-id>/

Do not place secrets in source manifests or reports. Do not use previously exposed/old credentials.

## 1. Source and rights inventory

| Source / URL or catalog ID | Coverage and version | Datum, cadence, update | Rights and present use |
|---|---|---|---|
| Live MRC recent telemetry API: https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/stations | Current portfolio response contains 79 IDs; this is the preview catalog, not proof that all 79 are HYCOS or covered by one model. No dataset release/version identifier supplied in the checked response. | Per-record UTC timestamps carry Z. Payload has no unit field; MRC display reference is m. Station datum/timezone metadata are missing for many records. MRC reports 15-minute telemetry for the 45-station HYCOS network; do not infer that cadence for every catalog ID. | User authorized public display of the current 79 IDs, recorded separately in the checkout. MRC-issued telemetry reuse license and rights to redistribute derived data are not attached or assessed. |
| MRC Data Portal terms: https://portal.mrcmekong.org/about/terms-of-service | Portal metadata/catalog; dataset coverage and version must be taken from each selected record. | Dataset-specific metadata. | Visitors can view metadata; registered-user downloads/purchases and category fees may apply. Obtain the selected dataset terms and derivative rights before use. A portal listing is not itself a reuse license. |
| MRC PMFM hydrological station metadata: https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/ | Station-specific metadata; not a 2D terrain/model dataset. | Datum reference varies by national context; the page identifies Hondau for Vietnam and Hatien for Cambodia/Laos and Kolak for Thailand. Confirm the datum and gauge zero for each selected station; do not generalize from country alone. No forecast cadence. | Cite the page; obtain rights for any downloaded underlying data separately. |
| MRC Lower Mekong Basin Atlas 2023, PDF: https://www.mrcmekong.org/?document_id=01YJPZCU7ZJ37EC6C2WZFKHKOWAK4T7ZN7&download_document=1&name=The-Mekong-Atlas-2023-%28Lower-Mekong-Basin-Atlas-2023%29.pdf | Lower Mekong basin atlas; 2023 edition. Useful for context and network metadata, not surveyed channel geometry or 79 station-domain topology. | Static publication; no operational cadence. Datum is layer-specific and must be checked from metadata. | Obtain layer-level reuse terms before extracting, redistributing, or making derivatives. |
| MRC Annual Hydrology, Flood and Drought Report 2023, DOI 10.52107/mrc.CXAJVT: https://www.mrcmekong.org/publications/annual-mekong-hydrology-flood-and-drought-report-2023-2/ | 2023 wet-season reporting; Sentinel-1/GEE flood mapping and country summaries. It is not a locally supplied georeferenced raster/depth truth set for this checkout. | Annual retrospective, not live forcing. Map datum/accuracy must be established from product metadata. | Report terms permit educational/nonprofit use with attribution and notification; commercial use requires written permission. Confirm terms for the actual layer and derivatives. |
| Published Dong Thap HEC-RAS 2D study, DOI 10.3390/w12010071: https://www.mdpi.com/2073-4441/12/1/71 | About 90% of Dong Thap in the article; 5 m DEM described as VINANREN/MONRE 2014; daily water levels 1996–2016. Calibration and validation periods/sites are described in the paper. No runnable package/data found locally. | Static model study; daily gauge series. Datum/vertical transformation must be obtained from source data and model package. | Article is CC BY, but that does not establish rights to the source DEM, gauge exports, or downloadable project files. Request those terms separately. This is a candidate to investigate, not an admitted model. |
| Copernicus DEM GLO-30 candidate; catalog ID COP-DEM_GLO-30-DGED or COP-DEM_GLO-30-DTED: https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM | Global land, 1 arc-second / about 30 m; current release noted as 2024_1. Not acquired into the checkout. | Static DSM, mainly source acquisitions 2011–2015; WGS84 horizontal and EGM2008 vertical reference options. It includes vegetation/structures and is not channel bathymetry; hydro-consistency is not guaranteed. | Free/open with attribution under collection terms. Verify the actual download's license and provenance. The 30 m view service has a registration requirement noted by CDSE in 2026; do not confuse access with acquisition or model suitability. |
| Natural Earth locator: mekong_mlops/web/preview/station-basemap-manifest.json | Generalized country, river and lake centerlines; manifest extent 99.388–108.83324 E, 9.084–22.66597 N; manifest identifies Natural Earth 5.0.0/5.1.1 layers. Present locally as locator only. | Static generalized mapping layers; no hydraulic datum or telemetry cadence. | Public domain per Natural Earth terms; attribution is included. Explicitly unsuitable for station-reach topology, surveyed sections, flood extent, or depth. |

## 2. Local inventory and model suitability

The Windows checkout has the 79-station live catalog, telemetry history and three point water-level joblib models (15-minute step 1, 4 and 24). Those artifacts are not a 2D hydraulic model. Two stations currently have station-specific point forecasts; these are not validated flow boundaries or flood-depth predictions.

The checked 2D inventory found no model project/package, terrain raster, bathymetry, surveyed cross-sections, hydraulic structures, verified 2D boundary inputs, or independent local georeferenced flood extent/depth labels. The two ZIP basemap archives are Natural Earth locator data. No matching model/terrain package was found in the checked Windows Downloads folder. This is a bounded checkout/download inventory, not proof that no source exists elsewhere.

## 3. Required acquisition package

First ask whether the user already has a compatible, independently validated model package. If so, place the original package and its license/terms together under the incoming folder. Include native files and do not convert or overwrite the source.

If no package passes admission, use this priority for each authoritative domain after its polygon/topology prerequisite: verify live boundary inputs first; then terrain and channel sections; then structures; then independent validation labels. Preserve the publication and derivative-rights checks for every input. The inventory follows:

1. Domain polygon and station-to-reach/topology mapping, with publisher/catalog record, version, CRS, vertical datum, source date, coverage, and proof of hydraulic connectivity.
2. Terrain/DEM with resolution, acquisition date, vertical datum/geoid, transformation, uncertainty, nodata handling, and rights. For an estuary/delta, include channel bathymetry and surveyed cross-sections; a land DEM alone is not enough.
3. Banks, levees, gates, bridges, embankments, and other flow controls with geometry, crest/invert elevations, survey date, datum, and rights.
4. Upstream, downstream, and lateral boundary hydrographs or stage/flow observations; required rainfall/runoff inputs; units, timezone, cadence, quality flags, gaps, update schedule, operational endpoint/catalog ID, and access/redistribution terms.
5. Gauge observations for calibration and separate, independent event-based flood extent and depth observations for validation. Include georeferencing, acquisition time, vertical reference, uncertainty/resolution, coverage, missing-data masks, and explicit partition eligibility.
6. Documentation needed to reproduce the model: solver/version, mesh, roughness, initial conditions, boundary definitions, calibration parameters, validation report, run instructions, known limitations, and expected compute/resources.

Do not split or label the 79 stations into domains until authoritative topology/polygons arrive. If a supplied model only covers part of the catalog, record the covered IDs and leave all other IDs explicitly unassigned.

## 4. Required source_manifest.json

A blank template is staged at artifacts/mrc/2d_inputs/incoming/source_manifest.template.json. Copy it beside each package as source_manifest.json and fill only fields supported by the source evidence. It must state:

- publisher and source URL/catalog ID; exact dataset and release/version; acquisition date; original filenames and SHA-256 hashes;
- geographic coverage and any station/domain IDs; horizontal CRS, vertical datum, geoid/transformation, units, nodata value, and uncertainty;
- time period, timestamps/timezone, cadence/update schedule, quality flags, and known gaps;
- license/terms URL and evidence; permission for model use, display, publication, redistribution, and derivatives; required attribution/notification and any commercial restrictions;
- whether the data are calibration, independent validation, or sealed holdout eligible, with event/date identifiers;
- contact or authorization reference if supplied by the user (never place credentials or tokens here).

Suggested intake structure:

    artifacts/mrc/2d_inputs/incoming/
      <source-or-package-id>/
        source_manifest.json
        original/
        checksums.sha256
        notes/

Keep original received files read-only. Record checksums before processing. Do not place purchased/licensed data in public web assets until the exact derivative rights are confirmed.

## 5. Immediate user handoff

Please provide either (a) an existing validated model package and its license/validation documentation, or (b) the authoritative domain polygons and station mapping plus the domain datasets listed above. For each source, the manifest fields above are required. If no domain polygons exist, the first acquisition blocker is authoritative station-to-reach topology and hydraulic domain boundaries; no defensible per-domain data request can be named until that is supplied.

Relevant terms and technical references are linked above. MRC portal access, a public article, or a public DEM catalog does not alone establish the data rights or inputs required for this system.
