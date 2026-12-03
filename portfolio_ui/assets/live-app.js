(function () {
  "use strict";

  const bootstrapNode = document.getElementById("mekong-bootstrap");
  let data = {};
  try { data = JSON.parse(bootstrapNode ? bootstrapNode.textContent : "{}"); }
  catch (_) { data = {}; }
  const browserBootAtUtc = new Date().toISOString();
  const el = (id) => document.getElementById(id);
  const ui = {
    stations: (data.station_list && data.station_list.stations) || [],
    selectedId: String(data.station_id || ""),
    detail: data.detail || null,
    history: data.history || null,
    mrcForecast: data.mrc_forecast || null,
    displayAssets: data.display_assets || {},
    references: data.references || {},
    health: data.health || null,
    comparison: data.comparison || null,
    period: data.period || "24h",
    start: data.start || "",
    end: data.end || "",
    comparePeriod: data.compare_period || "24h",
    compareStart: data.compare_start || "",
    compareEnd: data.compare_end || "",
    compareIds: (data.compare_ids || []).map(String),
    tab: data.tab || "stations",
    filters: Object.assign({search: "", country: "all", river: "all", status: "all"}, data.filters || {}),
    globalOffline: !navigator.onLine,
    alerts: [], alertKeys: new Set(), toastTimer: null
  };
  const SVG_NS = "http://www.w3.org/2000/svg";
  const mapExtent = {west: 99.388, south: 9.084, east: 108.83324, north: 22.66597};
  const colors = ["#27734e", "#287d9d", "#b46e2d", "#7b5ca4", "#b04c47", "#4e7c87"];
  const horizons = {15: "+15 min", 60: "+1 hour", 360: "+6 hours"};
  const sessionKey = "mekong-live-html-v1";

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[char]));
  }
  function svgNode(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach((key) => node.setAttribute(key, attrs[key]));
    return node;
  }
  function time(value) {
    if (!value) return "—";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return "—";
    return parsed.toLocaleString("en-GB", {timeZone: "UTC", year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false}) + " UTC";
  }
  function statusText(status) {
    const labels = {
      LIVE_VERIFIED: "LIVE VERIFIED", LIVE_AWAITING_NEXT_MEASUREMENT: "LIVE · WAITING",
      LIVE_BLOCKED: "LIVE BLOCKED", NOT_COLLECTED: "NOT COLLECTED", STALE: "STALE",
      SOURCE_ERROR: "SOURCE ERROR", METADATA_INCOMPLETE: "METADATA CHECK",
      NOT_ELIGIBLE_NO_VERIFIED_BENCHMARK: "NO VERIFIED MODEL"
    };
    return labels[status] || String(status || "CHECKING").replace(/_/g, " ");
  }
  function statusClass(status) {
    if (["LIVE_VERIFIED", "LIVE_AWAITING_NEXT_MEASUREMENT", "OK", "READY", "AVAILABLE", "RECENT"].includes(status)) return "live";
    if (["STALE", "SOURCE_ERROR", "STALE_OR_ERROR", "METADATA_INCOMPLETE", "EXPIRED"].includes(status)) return "error";
    return "pending";
  }
  function selectedStation() {
    return ui.stations.find((station) => String(station.station_id) === ui.selectedId) || null;
  }
  function setUrl(updates, removeKeys) {
    const params = new URLSearchParams(location.search);
    (removeKeys || []).forEach((key) => params.delete(key));
    Object.keys(updates || {}).forEach((key) => {
      const value = updates[key];
      if (value == null || value === "") params.delete(key);
      else params.set(key, String(value));
    });
    const query = params.toString();
    return location.pathname + (query ? "?" + query : "") + location.hash;
  }
  function navigate(updates, removeKeys) {
    location.assign(setUrl(updates, removeKeys));
  }
  function syncFilterQuery() {
    const url = setUrl({q: ui.filters.search, country: ui.filters.country, river: ui.filters.river, status: ui.filters.status});
    history.replaceState(null, "", url);
  }
  function addAlert(kind, title, detail, key, when) {
    if (ui.alertKeys.has(key)) return;
    ui.alertKeys.add(key);
    ui.alerts.unshift({kind, title, detail, when: when || new Date().toISOString()});
    ui.alerts = ui.alerts.slice(0, 40);
    ui.alertKeys = new Set(ui.alerts.map((item) => item.key).filter(Boolean).concat(Array.from(ui.alertKeys).slice(-120)));
    saveSession();
    renderAlerts();
    showToast(title + " — " + detail);
  }
  function loadSession() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(sessionKey) || "{}");
      ui.alerts = Array.isArray(saved.alerts) ? saved.alerts.slice(0, 40) : [];
      ui.alertKeys = new Set(Array.isArray(saved.alertKeys) ? saved.alertKeys.slice(-160) : []);
      const priorStates = saved.sourceStates || {};
      if (saved.dashboardOffline === true && navigator.onLine) {
        addAlert("recovery", "Dashboard connection restored", "A refreshed Windows HTML snapshot is available.", "dashboard:recovery:" + data.server_time_utc, data.server_time_utc);
      }
      if (navigator.onLine) {
        (ui.stations || []).forEach((station) => {
          const id = String(station.station_id || "");
          const currentBad = sourceBad(station);
          if (Object.prototype.hasOwnProperty.call(priorStates, id)) {
            if (!priorStates[id] && currentBad) addAlert("loss", "MRC source unavailable", (station.name || id) + " · " + (station.observation_reason || "latest poll did not yield a current measurement"), "source:loss:" + id + ":" + (station.source_poll_at_utc || station.status), station.source_poll_at_utc);
            else if (priorStates[id] && !currentBad) addAlert("recovery", "MRC source recovered", (station.name || id) + " · " + statusText(station.status), "source:recovery:" + id + ":" + (station.source_poll_at_utc || station.status), station.source_poll_at_utc);
          }
          priorStates[id] = currentBad;
          processThresholdAlerts(station);
        });
      }
      ui.globalOffline = !navigator.onLine;
      saveSession(priorStates);
    } catch (_) {
      ui.alerts = [];
      ui.alertKeys = new Set();
      ui.globalOffline = !navigator.onLine;
    }
  }
  function saveSession(sourceStates) {
    try {
      const current = JSON.parse(sessionStorage.getItem(sessionKey) || "{}");
      const keys = Array.from(ui.alertKeys).slice(-160);
      sessionStorage.setItem(sessionKey, JSON.stringify({
        alerts: ui.alerts.slice(0, 40), alertKeys: keys,
        sourceStates: sourceStates || current.sourceStates || {},
        dashboardOffline: ui.globalOffline
      }));
    } catch (_) { /* The live page remains usable when browser storage is disabled. */ }
  }
  function sourceBad(station) {
    return ["SOURCE_ERROR", "ERROR"].includes(station.source_poll_status) || ["SOURCE_ERROR", "STALE"].includes(station.status);
  }
  function verifiedThresholds(station) {
    const metadata = station.observation_metadata || {};
    const block = station.threshold_status || {};
    if (block.status !== "VERIFIED" || !Array.isArray(block.thresholds)) return [];
    const now = Date.now();
    return block.thresholds.filter((threshold) => {
      const value = Number(threshold.level_m == null ? threshold.threshold_m : threshold.level_m);
      const begins = Date.parse(threshold.effective_from_utc || "");
      const ends = Date.parse(threshold.effective_through_utc || "");
      return threshold.verified === true && Number.isFinite(value)
        && String(threshold.unit || "").toLowerCase() === String(metadata.unit || "m").toLowerCase()
        && String(threshold.vertical_datum || "") === String(metadata.vertical_datum || station.vertical_datum || "")
        && Number.isFinite(begins) && Number.isFinite(ends) && begins <= now && now <= ends;
    });
  }
  function processThresholdAlerts(station) {
    verifiedThresholds(station).forEach((threshold) => {
      const value = Number(threshold.level_m == null ? threshold.threshold_m : threshold.level_m);
      const measurement = station.latest_measurement || {};
      if (Number(measurement.water_level_m) >= value && measurement.measured_at_utc) {
        addAlert("threshold", "Observed threshold exceeded", (station.name || station.station_id) + " · " + threshold.label, "threshold:obs:" + station.station_id + ":" + threshold.id + ":" + measurement.measured_at_utc, measurement.measured_at_utc);
      }
      if (station.forecast_status === "READY") (station.forecast || []).forEach((forecast) => {
        if (forecast.benchmark_status === "POINT_FORECAST_VERIFIED" && Number(forecast.predicted_water_level_m) >= value && forecast.target_at_utc) {
          addAlert("threshold", "Forecast threshold exceeded", (station.name || station.station_id) + " · " + threshold.label + " · valid " + time(forecast.target_at_utc), "threshold:forecast:" + station.station_id + ":" + threshold.id + ":" + forecast.target_at_utc, forecast.generated_at_utc || station.forecast_generated_at_utc);
        }
      });
    });
  }
  function renderAlerts() {
    if (!el("alert-count")) return;
    el("alert-count").textContent = String(ui.alerts.length);
    const root = el("alert-list");
    if (!ui.alerts.length) {
      root.innerHTML = '<li class="muted">No events recorded in this browser session. Source loss and recovery events appear here.</li>';
      return;
    }
    root.innerHTML = ui.alerts.map((item) => '<li class="alert-item"><span class="alert-kind ' + (item.kind === "loss" ? "loss" : "") + '">' + esc(item.kind.toUpperCase()) + '</span><span class="alert-text"><b>' + esc(item.title) + '</b><br>' + esc(item.detail) + '<small>' + esc(time(item.when)) + ' · dashboard snapshot</small></span></li>').join("");
  }
  function showToast(message) {
    if (!el("alert-toast")) return;
    const toast = el("alert-toast");
    toast.textContent = message;
    toast.hidden = false;
    if (ui.toastTimer) clearTimeout(ui.toastTimer);
    ui.toastTimer = setTimeout(() => { toast.hidden = true; }, 6500);
    if (el("toast")) el("toast").textContent = message;
  }
  function renderConnection() {
    const live = (ui.stations || []).some((station) => ["LIVE_VERIFIED", "LIVE_AWAITING_NEXT_MEASUREMENT"].includes(station.status));
    const checked = time(data.server_time_utc);
    el("connection-label").textContent = ui.globalOffline ? "Offline · last HTML snapshot" : live ? "MRC telemetry snapshot" : "MRC data needs attention";
    el("overall-state").textContent = ui.globalOffline ? "OFFLINE · STALE" : live ? "LIVE DATA" : "CHECK STATUS";
    el("overall-state").className = "state-chip " + (ui.globalOffline ? "state-stale" : live ? "state-live" : "state-wait");
    el("connection-dot").classList.toggle("on", live && !ui.globalOffline);
    el("updated-at").textContent = "Snapshot " + checked + " · ready " + time(data.rendered_at_utc);
    el("freshness-limit").textContent = String((data.station_list || {}).freshness_limit_minutes || 30) + " minutes";
    el("hero-count").textContent = ui.stations.length + " catalog stations";
    el("footer-source").textContent = ui.globalOffline ? "Source status: cached HTML; values marked stale" : live ? "Source status: MRC telemetry snapshot" : "Source status: blocked or stale measurements";
    const notice = el("connection-notice");
    notice.hidden = !ui.globalOffline;
    if (ui.globalOffline) notice.textContent = "This page is offline. Values are the last HTML snapshot and are marked stale; forecasts are hidden. Reconnect, then use Retry.";
  }
  function setOffline() {
    if (ui.globalOffline) return;
    ui.globalOffline = true;
    saveSession();
    renderConnection();
    renderStations();
    renderDetail();
    addAlert("loss", "Dashboard connection lost", "The current HTML snapshot is retained and marked stale. Forecasts are hidden until refresh.", "dashboard:loss:" + data.server_time_utc, new Date().toISOString());
  }

  function filteredStations() {
    const q = ui.filters.search.trim().toLocaleLowerCase();
    return ui.stations.filter((station) => {
      const haystack = [station.station_id, station.name, station.river, station.country].join(" ").toLocaleLowerCase();
      const live = ["LIVE_VERIFIED", "LIVE_AWAITING_NEXT_MEASUREMENT"].includes(station.status);
      const stale = ["STALE", "SOURCE_ERROR"].includes(station.status);
      return (!q || haystack.includes(q))
        && (ui.filters.country === "all" || (station.country || "Unknown country") === ui.filters.country)
        && (ui.filters.river === "all" || (station.river || "Unknown river") === ui.filters.river)
        && (ui.filters.status === "all" || (ui.filters.status === "live" && live)
          || (ui.filters.status === "stale" && stale)
          || (ui.filters.status === "blocked" && !live && !stale));
    });
  }
  function drawMap(rows) {
    const map = el("station-map");
    map.replaceChildren();
    const points = (rows || []).filter((station) => Number.isFinite(Number(station.latitude)) && Number.isFinite(Number(station.longitude)))
      .map((station) => ({station, lat: Number(station.latitude), lon: Number(station.longitude)}));
    if (!points.length) {
      const label = svgNode("text", {x: 310, y: 255, "text-anchor": "middle", class: "map-axis"});
      label.textContent = "Verified station coordinates are unavailable"; map.append(label); return;
    }
    const inside = points.every((point) => point.lon >= mapExtent.west && point.lon <= mapExtent.east && point.lat >= mapExtent.south && point.lat <= mapExtent.north);
    let bounds = mapExtent;
    if (!inside) {
      const minLon = Math.min(...points.map((point) => point.lon)), maxLon = Math.max(...points.map((point) => point.lon));
      const minLat = Math.min(...points.map((point) => point.lat)), maxLat = Math.max(...points.map((point) => point.lat));
      const pad = Math.max(.2, (maxLon - minLon) * .06, (maxLat - minLat) * .06);
      bounds = {west: minLon - pad, east: maxLon + pad, south: minLat - pad, north: maxLat + pad};
    } else map.append(svgNode("image", {href: "./assets/station-basemap.svg", x: 0, y: 0, width: 620, height: 520, "aria-hidden": "true"}));
    const left = 150, right = 470, top = 22, bottom = 490;
    const mercator = (lat) => Math.log(Math.tan(Math.PI / 4 + Math.max(-85, Math.min(85, lat)) * Math.PI / 360));
    const northY = mercator(bounds.north), southY = mercator(bounds.south), spanY = Math.max(.001, northY - southY);
    for (let index = 0; index <= 5; index += 1) {
      const x = left + (right - left) * index / 5, y = top + (bottom - top) * index / 5;
      map.append(svgNode("line", {x1: x, y1: top, x2: x, y2: bottom, class: "map-grid"}), svgNode("line", {x1: left, y1: y, x2: right, y2: y, class: "map-grid"}));
      const longitude = svgNode("text", {x, y: 508, "text-anchor": "middle", class: "map-axis"});
      longitude.textContent = (bounds.west + (bounds.east - bounds.west) * index / 5).toFixed(1) + "°E";
      const latitudeValue = 2 * Math.atan(Math.exp(northY - spanY * index / 5)) - Math.PI / 2;
      const latitude = svgNode("text", {x: 143, y: y + 3, "text-anchor": "end", class: "map-axis"});
      latitude.textContent = (latitudeValue * 180 / Math.PI).toFixed(1) + "°N"; map.append(longitude, latitude);
    }
    const note = svgNode("text", {x: left + 5, y: 15, class: "map-note"});
    note.textContent = inside ? "MRC station coordinates · Natural Earth context only" : "MRC station coordinates · generalized extent"; map.append(note);
    points.forEach(({station, lat, lon}) => {
      const x = left + (lon - bounds.west) / Math.max(.0001, bounds.east - bounds.west) * (right - left);
      const y = top + (northY - mercator(lat)) / spanY * (bottom - top);
      const group = svgNode("g", {class: "station-marker " + (station.country === "Viet Nam" ? "vietnam" : "upstream") + " " + statusClass(station.status) + (String(station.station_id) === ui.selectedId ? " selected" : ""), tabindex: "0", role: "button", "data-station-id": station.station_id, "aria-label": "Select " + (station.name || "station") + " " + station.station_id + ", " + statusText(station.status)});
      const title = svgNode("title", {}); title.textContent = (station.name || "Unknown") + " · " + station.station_id + " · " + (station.river || "River unavailable") + " · " + statusText(station.status);
      group.append(title, svgNode("circle", {cx: x, cy: y, r: 9, class: "marker-halo"}), svgNode("circle", {cx: x, cy: y, r: 4, class: "marker-dot"}));
      map.append(group);
    });
  }
  function renderStations() {
    const rows = filteredStations();
    el("visible-count").textContent = rows.length + " shown";
    el("station-count").textContent = ui.stations.length + " catalog stations · select a marker or row";
    drawMap(rows);
    if (!rows.length) { el("station-grid").innerHTML = '<div class="empty-card"><p>No stations match these filters.</p></div>'; return; }
    el("station-grid").innerHTML = rows.map((station) => {
      const id = String(station.station_id), reading = station.latest_measurement || {};
      const stale = ui.globalOffline, cls = stale ? "error" : statusClass(station.status), label = stale ? "STALE · LAST KNOWN" : statusText(station.status);
      return '<a class="station-row ' + (id === ui.selectedId ? "selected" : "") + '" href="' + esc(setUrl({station_id: id, tab: "stations"})) + '" data-station-id="' + esc(id) + '" aria-current="' + (id === ui.selectedId ? "true" : "false") + '"><span><span class="station-name">' + esc(station.name || id) + '</span><span class="station-id">MRC ' + esc(id) + ' · ' + esc(station.river || "River not verified") + '</span><span class="status-label ' + cls + '">' + esc(label) + '</span></span><span class="row-reading"><strong>' + (reading.water_level_m == null ? "—" : Number(reading.water_level_m).toFixed(3) + " m") + '</strong><small>' + esc(time(reading.measured_at_utc)) + '</small></span></a>';
    }).join("");
  }
  function renderOptions() {
    const countries = Array.from(new Set(ui.stations.map((station) => station.country || "Unknown country"))).sort();
    const rivers = Array.from(new Set(ui.stations.map((station) => station.river || "Unknown river"))).sort();
    el("country-filter").innerHTML = '<option value="all">All countries</option>' + countries.map((item) => '<option value="' + esc(item) + '">' + esc(item) + '</option>').join("");
    el("river-filter").innerHTML = '<option value="all">All rivers</option>' + rivers.map((item) => '<option value="' + esc(item) + '">' + esc(item) + '</option>').join("");
    el("country-filter").value = countries.includes(ui.filters.country) ? ui.filters.country : "all";
    el("river-filter").value = rivers.includes(ui.filters.river) ? ui.filters.river : "all";
    el("station-search").value = ui.filters.search;
    el("status-filter").value = ["all", "live", "stale", "blocked"].includes(ui.filters.status) ? ui.filters.status : "all";
    const chosen = ui.compareIds.length ? ui.compareIds : [ui.selectedId];
    el("compare-stations").innerHTML = ui.stations.map((station) => '<option value="' + esc(station.station_id) + '">' + esc(station.name || station.station_id) + ' · ' + esc(station.station_id) + ' · ' + esc(station.country || "country unavailable") + '</option>').join("");
    chosen.forEach((id) => { const option = Array.from(el("compare-stations").options).find((item) => item.value === id); if (option) option.selected = true; });
    el("compare-period").value = ui.comparePeriod;
    el("compare-start").value = ui.compareStart;
    el("compare-end").value = ui.compareEnd;
    el("history-range") && (el("history-range").value = ui.period);
  }

  function renderPhotoBlock(station) {
    const root = el("station-photo-content"), photo = ui.displayAssets.photo;
    if (!root) return;
    if (!photo) {
      root.innerHTML = '<p class="missing-source">' + esc(ui.displayAssets.photo_reason || ("No station-specific photo asset is mapped for catalog station " + ui.selectedId + ".")) + '</p>';
      return;
    }
    root.innerHTML = '<figure class="station-photo-figure"><img loading="lazy" decoding="async" src="' + esc(photo.url) + '" alt="Mekong station context for ' + esc(station.name || ui.selectedId) + '"><figcaption>'
      + '<a href="' + esc(photo.source_url) + '" rel="noopener noreferrer">Photo source: ' + esc(photo.source_name) + '</a> · article published ' + esc(photo.published_date || "date not supplied") + ' · capture date not stated. The measurement readout is separate and is not aligned to the photographed waterline.</figcaption></figure>';
  }
  function profileSvg(profile) {
    const points = Array.isArray(profile.points) ? profile.points.filter((point) => Number.isFinite(Number(point.x)) && Number.isFinite(Number(point.y))) : [];
    if (points.length < 2) return '<p class="missing-source">The MRC profile does not contain enough valid coordinate pairs to draw.</p>';
    const xs = points.map((point) => Number(point.x)), ys = points.map((point) => Number(point.y));
    let minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    if (maxX === minX) maxX = minX + 1;
    if (maxY === minY) maxY = minY + 1;
    const left = 52, right = 660, top = 24, bottom = 250;
    const xp = (value) => left + (Number(value) - minX) / (maxX - minX) * (right - left);
    const yp = (value) => bottom - (Number(value) - minY) / (maxY - minY) * (bottom - top);
    const path = points.map((point, index) => (index ? "L" : "M") + xp(point.x).toFixed(1) + " " + yp(point.y).toFixed(1)).join(" ");
    const dots = points.map((point) => '<circle cx="' + xp(point.x).toFixed(1) + '" cy="' + yp(point.y).toFixed(1) + '" r="2.2" class="profile-point"><title>x=' + esc(point.x) + ', y=' + esc(point.y) + '</title></circle>').join("");
    const xLabel = esc(profile.x_unit || "unit not supplied"), yLabel = esc(profile.y_unit || "unit and vertical datum not supplied");
    return '<svg class="mrc-profile" viewBox="0 0 700 300" role="img" aria-label="MRC schematic profile using source coordinate pairs; units and datum are not supplied">'
      + '<line x1="' + left + '" y1="' + bottom + '" x2="' + right + '" y2="' + bottom + '" class="profile-axis"/><line x1="' + left + '" y1="' + top + '" x2="' + left + '" y2="' + bottom + '" class="profile-axis"/>'
      + '<path d="' + path + '" class="profile-line"/>' + dots
      + '<text x="' + left + '" y="286" class="chart-axis-text">Source x · ' + xLabel + ' · ' + esc(minX) + ' to ' + esc(maxX) + '</text>'
      + '<text x="' + (left + 10) + '" y="16" class="chart-axis-text">Source y · ' + yLabel + ' · ' + esc(minY) + ' to ' + esc(maxY) + '</text></svg>';
  }
  function renderProfileBlock(station) {
    const root = el("station-profile-content"), profile = ui.displayAssets.cross_section;
    if (!root) return;
    if (!profile) {
      root.innerHTML = '<svg class="mrc-profile illustrative-profile" viewBox="0 0 700 300" role="img" aria-label="Illustrative channel profile, not station geometry"><path d="M55 75 C150 125 210 220 350 225 C500 225 570 120 645 75" class="profile-line"/><text x="350" y="275" text-anchor="middle" class="chart-axis-text">Illustrative placeholder · not station geometry or to scale</text></svg>'
        + '<p class="missing-source">' + esc(ui.displayAssets.cross_section_reason || ("No verified MRC cross-section is mapped for station " + ui.selectedId + ".")) + '</p>';
      return;
    }
    const marker = profile.water_marker_m == null ? "not supplied" : Number(profile.water_marker_m).toFixed(3) + " m";
    const stationPageDatum = profile.station_page_zero_gauge_above_msl_m == null ? "not supplied" : Number(profile.station_page_zero_gauge_above_msl_m).toFixed(3) + " m above MSL";
    root.innerHTML = '<div class="mrc-profile-wrap">' + profileSvg(profile) + '<aside class="profile-source-values"><span>MRC source water marker w</span><strong>' + esc(marker) + '</strong><small>Shown as a number only; not aligned to the profile because source coordinates lack verified units and vertical datum.</small><small>Station page zero gauge: ' + esc(stationPageDatum) + '. No conversion applied.</small></aside></div>'
      + '<p class="illustrative-note"><b>MRC schematic.</b> Source coordinates are shown as supplied. X/Y units and vertical datum are not stated; this is not surveyed or engineering geometry. Source retrieved ' + esc(time(profile.retrieved_at_utc)) + ' · <a href="' + esc(profile.source_url) + '" rel="noopener noreferrer">MRC profile source</a>.</p>';
  }
  function drawSelectedLevel(station) {
    const select = el("waterline-mode"), reading = el("profile-level-reading");
    if (!select || !reading) return;
    const measurement = station.latest_measurement || {};
    const forecasts = station.forecast || [];
    const mode = select.value;
    let value = measurement.water_level_m, label = "Latest observed";
    let validAt = measurement.measured_at_utc;
    if (mode !== "observed") {
      const forecast = forecasts.find((item) => Number(item.horizon_minutes) === Number(mode));
      if (!forecast || ui.globalOffline) { value = null; validAt = null; label = horizons[Number(mode)] || "Forecast"; }
      else { value = forecast.predicted_water_level_m; validAt = forecast.target_at_utc; label = horizons[Number(mode)] || "Forecast"; }
    }
    const unit = (station.observation_metadata || {}).unit || "m";
    reading.innerHTML = '<span>' + esc(label) + '</span><strong>' + (Number.isFinite(Number(value)) ? Number(value).toFixed(3) + ' ' + esc(unit) : '—') + '</strong><small>' + (validAt ? esc(time(validAt)) : 'No fresh value available') + ' · numeric readout only; no spatial alignment to the profile.</small>';
    Array.from(select.options).forEach((option) => {
      if (option.value === "observed") return;
      option.disabled = ui.globalOffline || !forecasts.some((item) => Number(item.horizon_minutes) === Number(option.value));
    });
    if (select.value !== "observed" && select.selectedOptions[0] && select.selectedOptions[0].disabled) select.value = "observed";
  }
  function renderMrcForecast(station) {
    const root = el("mrc-forecast-panel"), forecast = ui.mrcForecast || {};
    if (!root) return;
    if (ui.globalOffline) { root.innerHTML = '<p class="forecast-empty">Hidden while offline. The page contains only the last snapshot.</p>'; return; }
    const freshness = statusText(forecast.status);
    const issue = forecast.issue_at_utc || forecast.issue_date || "not supplied by source";
    const range = (forecast.forecast_valid_from || "not supplied") + " to " + (forecast.forecast_valid_through || "not supplied") + " (date-only)";
    const rows = (forecast.forecast || []).map((item) => '<tr><td>' + esc(item.valid_date) + '</td><td>' + (item.water_level_m == null ? "—" : Number(item.water_level_m).toFixed(3) + ' m') + '</td><td>Forecast date</td></tr>').join("");
    const obs = (forecast.observations || []).map((item) => '<tr><td>' + esc(item.valid_date) + '</td><td>' + (item.water_level_m == null ? "—" : Number(item.water_level_m).toFixed(3) + ' m') + '</td><td>Observed date</td></tr>').join("");
    const values = rows || obs ? '<table class="data-table"><thead><tr><th>Source date</th><th>Water level</th><th>Record</th></tr></thead><tbody>' + obs + rows + '</tbody></table>' : '<p class="forecast-empty">' + esc(forecast.reason || "No mapped official forecast values are available for this station.") + '</p>';
    root.innerHTML = '<div class="forecast-source-head"><b>MRC official forecast</b><span class="status-label ' + statusClass(forecast.status) + '">' + esc(freshness) + '</span></div>'
      + '<p>Source: <a href="' + esc(forecast.source_url || "https://ffw.mrcmekong.org/bulletin.php") + '" rel="noopener noreferrer">MRC Regional Flood and Drought Management Centre</a> · station code ' + esc(forecast.mrc_ffw_station_code || "not mapped") + '</p>'
      + '<p>Retrieved ' + esc(time(forecast.retrieved_at_utc)) + ' · issue date/time ' + esc(issue) + ' · valid ' + esc(range) + '</p>'
      + '<p>Unit ' + esc(forecast.unit || "not supplied") + ' · datum ' + esc(forecast.vertical_datum || "not supplied") + ' · no datum conversion applied.</p>'
      + (forecast.reason ? '<p class="source-warning">' + esc(forecast.reason) + '</p>' : "") + values;
  }
  function renderResearchForecast(station) {
    const root = el("research-forecast-panel"), forecasts = ui.globalOffline ? [] : (station.forecast || []);
    const cards = [15, 60, 360].map((minutes) => {
      const item = forecasts.find((value) => Number(value.horizon_minutes) === minutes);
      const reason = ui.globalOffline ? "Hidden while offline." : station.forecast_reason || "No verified forecast for this horizon.";
      return item ? '<div class="forecast-cell"><span>' + esc(horizons[minutes]) + ' · verified point forecast</span><strong>' + Number(item.predicted_water_level_m).toFixed(3) + ' m</strong><small>Target ' + esc(time(item.target_at_utc)) + '<br>Generated ' + esc(time(item.generated_at_utc || station.forecast_generated_at_utc)) + '<br>Model ' + esc(item.model_version || station.model_version || "version unavailable") + '</small></div>'
        : '<div class="forecast-cell"><span>' + esc(horizons[minutes]) + '</span><strong>—</strong><small>' + esc(reason) + '</small></div>';
    }).join("");
    root.innerHTML = '<div class="forecast-source-head"><b>Mekong Signals research forecast</b><span class="status-label ' + statusClass(ui.globalOffline ? "STALE" : station.forecast_status) + '">' + esc(ui.globalOffline ? "HIDDEN · OFFLINE" : statusText(station.forecast_status)) + '</span></div>'
      + '<p>Point estimates only · base measurement ' + esc(time((station.latest_measurement || {}).measured_at_utc)) + ' · generated ' + esc(time(station.forecast_generated_at_utc)) + ' · not an official warning.</p>'
      + '<div class="forecast-strip">' + cards + '</div>';
  }
  function setupLazyBlocks(station) {
    const loaders = {
      photo: () => renderPhotoBlock(station),
      profile: () => { renderProfileBlock(station); drawSelectedLevel(station); },
      forecasts: () => { renderMrcForecast(station); renderResearchForecast(station); }
    };
    const blocks = Array.from(document.querySelectorAll("[data-lazy-block]"));
    const load = (block) => {
      if (block.dataset.loaded === "true") return;
      const action = loaders[block.dataset.lazyBlock];
      if (action) action();
      block.dataset.loaded = "true";
      if (observer) observer.unobserve(block);
    };
    let observer = null;
    if ("IntersectionObserver" in window) {
      observer = new IntersectionObserver((entries) => entries.forEach((entry) => { if (entry.isIntersecting) load(entry.target); }), {rootMargin: "320px 0px"});
    }
    blocks.forEach((block) => {
      if (observer) observer.observe(block);
      else load(block);
    });
  }
  function renderHistoryChart(historyData, forecasts, stale) {
    const root = el("history-chart"); root.replaceChildren();
    const observations = stale ? [] : ((historyData && historyData.points) || []);
    const validForecasts = stale ? [] : (forecasts || []).filter((item) => Number.isFinite(Number(item.predicted_water_level_m)) && Date.parse(item.target_at_utc) >= Date.now());
    const values = observations.map((point) => Number(point.water_level_m)).concat(validForecasts.map((item) => Number(item.predicted_water_level_m))).filter(Number.isFinite);
    const minX = Date.parse((historyData && historyData.requested_start_utc) || observations[0] && observations[0].measured_at_utc || new Date().toISOString());
    const historyEnd = Date.parse((historyData && historyData.requested_end_utc) || new Date().toISOString());
    const maxX = Math.max(historyEnd, validForecasts.reduce((max, item) => Math.max(max, Date.parse(item.target_at_utc)), historyEnd), minX + 1);
    let low = values.length ? Math.min(...values) : 0, high = values.length ? Math.max(...values) : 1;
    if (high - low < .05) { low -= .05; high += .05; }
    const left = 54, right = 870, top = 20, bottom = 270, width = right - left, height = bottom - top;
    for (let i = 0; i <= 4; i += 1) {
      const y = top + height * i / 4;
      root.append(svgNode("line", {x1: left, y1: y, x2: right, y2: y, class: "chart-gridline"}));
      const label = svgNode("text", {x: left - 8, y: y + 3, "text-anchor": "end", class: "chart-axis-text"});
      label.textContent = (high - (high - low) * i / 4).toFixed(2); root.append(label);
    }
    const xFor = (value) => left + (Date.parse(value) - minX) / Math.max(1, maxX - minX) * width;
    const yFor = (value) => bottom - (Number(value) - low) / Math.max(.0001, high - low) * height;
    const groups = new Map();
    observations.forEach((point) => { const key = Number(point.segment || 0); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(point); });
    groups.forEach((points) => {
      if (!points.length) return;
      root.append(svgNode("path", {d: points.map((point, index) => (index ? "L" : "M") + xFor(point.measured_at_utc).toFixed(1) + " " + yFor(point.water_level_m).toFixed(1)).join(" "), class: "chart-line"}));
      points.forEach((point) => root.append(svgNode("circle", {cx: xFor(point.measured_at_utc), cy: yFor(point.water_level_m), r: 2.7, class: "chart-point"})));
    });
    if (observations.length && validForecasts.length) {
      const ordered = validForecasts.slice().sort((a, b) => Date.parse(a.target_at_utc) - Date.parse(b.target_at_utc));
      const path = [{at: observations[observations.length - 1].measured_at_utc, level: observations[observations.length - 1].water_level_m}].concat(ordered.map((item) => ({at: item.target_at_utc, level: item.predicted_water_level_m})));
      root.append(svgNode("path", {d: path.map((point, index) => (index ? "L" : "M") + xFor(point.at).toFixed(1) + " " + yFor(point.level).toFixed(1)).join(" "), class: "forecast-line"}));
    }
    [[left, minX], [right, maxX]].forEach(([x, value]) => { const label = svgNode("text", {x, y: 294, "text-anchor": x === left ? "start" : "end", class: "chart-axis-text"}); label.textContent = new Date(Number(value)).toLocaleString("en-GB", {timeZone: "UTC", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false}) + " UTC"; root.append(label); });
  }
  function renderDetail() {
    const payload = ui.detail, station = payload && payload.station;
    if (!station) { el("station-detail").innerHTML = '<div class="empty-card"><p>Station detail is unavailable in this Windows snapshot.</p><button id="detail-retry" class="button" type="button">Retry</button></div>'; return; }
    const measurement = station.latest_measurement || {}, meta = station.observation_metadata || {};
    const stale = ui.globalOffline;
    const notes = [station.observation_reason, (meta.gaps || []).length ? "Metadata gaps: " + meta.gaps.join(" ") : ""].filter(Boolean);
    el("station-detail").innerHTML = '<article class="detail-card"><header class="detail-head"><div><p class="eyebrow">SELECTED MRC STATION</p><h2>' + esc(station.name || ui.selectedId) + '</h2><div class="detail-subtitle">' + esc(ui.selectedId) + ' · ' + esc(station.country || "Country unavailable") + ' · ' + esc(station.river || "River unavailable") + '</div></div><span class="status-label ' + (stale ? "error" : statusClass(station.status)) + '">' + esc(stale ? "STALE · LAST KNOWN" : statusText(station.status)) + '</span></header>'
      + (notes.length ? '<p class="station-note">' + esc(notes.join(" ")) + '</p>' : "")
      + '<div class="measurement-card"><div><div class="level-number">' + (measurement.water_level_m == null ? "—" : Number(measurement.water_level_m).toFixed(3)) + '<small>' + esc(meta.unit || "m") + '</small></div><div class="level-label">LATEST OBSERVED WATER LEVEL</div></div><div class="time-pair">MEASURED <b>' + esc(time(measurement.measured_at_utc)) + '</b><br>RECEIVED <b>' + esc(time(measurement.received_at_utc)) + '</b><br>SNAPSHOT READ <b>' + esc(time(data.snapshot_read_started_at_utc || data.snapshot_read_at_utc)) + '</b><br>SNAPSHOT READY <b>' + esc(time(data.rendered_at_utc)) + '</b><br>SHOWN IN BROWSER <b>' + esc(time(browserBootAtUtc)) + '</b><br>AGE <b>' + (measurement.age_minutes == null ? "—" : esc(measurement.age_minutes) + " min") + '</b><br>DATUM <b>' + esc(meta.vertical_datum || station.vertical_datum || "Not verified") + '</b></div></div>'
      + '<section class="detail-section display-block" data-lazy-block="photo"><div class="detail-section-title"><div><p class="eyebrow">DISPLAY 1</p><h3>Station photo</h3></div></div><div id="station-photo-content" class="lazy-content"><p class="muted">Loading station photo and attribution…</p></div></section>'
      + '<section class="detail-section display-block" data-lazy-block="profile"><div class="detail-section-title"><div><p class="eyebrow">DISPLAY 2</p><h3>Water-level cross-section</h3></div><label class="history-controls">Level readout<select id="waterline-mode"><option value="observed">Latest observation</option><option value="15">Forecast · 15 min</option><option value="60">Forecast · 1 hour</option><option value="360">Forecast · 6 hours</option></select></label></div><div id="station-profile-content" class="lazy-content"><p class="muted">Loading mapped profile metadata…</p></div><div id="profile-level-reading" class="cross-reading lazy-content"></div></section>'
      + '<section class="detail-section display-block" data-lazy-block="forecasts"><div class="detail-section-title"><div><p class="eyebrow">DISPLAY 3</p><h3>Forecasts</h3></div></div><div class="forecast-panels"><section class="forecast-panel" id="mrc-forecast-panel"><p class="muted">Loading official MRC bulletin…</p></section><section class="forecast-panel" id="research-forecast-panel"><p class="muted">Loading research point forecast…</p></section></div></section>'
      + '<section class="detail-section"><div class="detail-section-title"><div><p class="eyebrow">OBSERVATION HISTORY</p><h3>Water-level timeline</h3></div><span id="datum-note">' + esc(meta.unit || "m") + ' · ' + esc(meta.vertical_datum || station.vertical_datum || "datum unavailable") + '</span></div><div class="history-controls"><label for="history-range">Window<select id="history-range"><option value="24h">24 hours</option><option value="7d">7 days</option><option value="season">Season · up to 180 days</option><option value="custom">Custom dates</option></select></label><label id="history-start-label" class="custom-date" for="history-start" hidden>From<input id="history-start" type="date"></label><label id="history-end-label" class="custom-date" for="history-end" hidden>Through<input id="history-end" type="date"></label><button id="history-retry" class="button" type="button">Refresh history</button></div><div id="history-meta" class="history-meta"></div><div class="chart-wrap"><svg id="history-chart" viewBox="0 0 900 310" role="img" aria-label="Observed water levels and project research forecast on a UTC axis"></svg></div><div class="export-actions"><button id="export-csv" class="button" type="button">Export CSV</button><button id="export-png" class="button" type="button">Export chart PNG</button></div></section>'
      + '<section class="detail-section"><div id="station-threshold" class="threshold-banner">Threshold status: unavailable.</div><div class="detail-subtitle">Source: MRC recent telemetry · source poll ' + esc(time(station.source_poll_at_utc)) + ' · HTTP ' + esc(station.source_poll_http_status || "not recorded") + ' · snapshot ' + esc(time(data.snapshot_read_at_utc)) + '</div></section></article>';
    el("history-range").value = ui.period;
    el("history-start").value = ui.start;
    el("history-end").value = ui.end;
    updateCustomControls();
    const history = ui.history || {};
    el("history-meta").textContent = data.history_error || (ui.globalOffline ? "Cached HTML snapshot; this history is stale while offline." : history.status
      ? history.status + " · " + (history.coverage_percent || 0) + "% of requested window · " + (history.point_count || 0) + " measurements · " + (history.cadence_minutes || "unknown") + " min median cadence · " + (history.gap_count || 0) + " gaps · longest " + (history.longest_gap_minutes || 0) + " min · data " + time(history.coverage_start_utc) + " to " + time(history.coverage_end_utc) + " · archive limit " + (history.archive_limit_days || 180) + " days" + (history.reason ? " · " + history.reason : "") : "History is unavailable for this station.");
    renderHistoryChart(ui.history, station.forecast, stale);
    renderThresholdDetail(station);
    setupLazyBlocks(station);
  }
  function renderThresholdDetail(station) {
    const threshold = station.threshold_status || (ui.references && ui.references.thresholds) || {};
    const root = el("station-threshold");
    root.textContent = "Threshold status: " + statusText(threshold.status) + ". " + (threshold.reason || "No verified threshold mapping, unit, vertical datum, and effective date are available; no exceedance is calculated.");
  }
  function updateCustomControls() {
    const custom = ui.period === "custom";
    if (el("history-start-label")) el("history-start-label").hidden = !custom;
    if (el("history-end-label")) el("history-end-label").hidden = !custom;
    const compareCustom = el("compare-period").value === "custom";
    document.querySelectorAll(".range-controls .custom-date").forEach((label) => { label.hidden = !compareCustom; });
  }

  function renderHealth() {
    const dataHealth = ui.health;
    if (!dataHealth) { el("health-checked").textContent = "Health snapshot was not included. Use Refresh status."; return; }
    el("health-checked").textContent = "Checked " + time(dataHealth.server_time_utc) + " · " + dataHealth.cadence_minutes + " min cadence";
    el("health-count").textContent = dataHealth.station_count + " stations";
    const threshold = dataHealth.thresholds || {};
    el("threshold-status").innerHTML = '<strong>Threshold alerts ' + (threshold.status === "VERIFIED" ? "active" : "unavailable") + '</strong><span>' + esc(threshold.reason || "No effective station thresholds have been verified. No exceedance signal is calculated.") + '</span>';
    const rows = (dataHealth.stations || []).map((station) => {
      const components = station.components || {};
      const cell = (name) => {
        const item = components[name] || {}, status = item.status || "UNKNOWN";
        return '<td><span class="health-state ' + esc(status.toLowerCase()) + '">' + esc(statusText(status)) + '</span>' + (name === "source" && item.last_poll_at_utc ? '<div class="table-reason">Last poll ' + esc(time(item.last_poll_at_utc)) + '</div>' : '') + '<div class="table-reason">' + esc(item.reason || "—") + '</div></td>';
      };
      return '<tr><td><b>' + esc(station.name || station.station_id) + '</b><br><span class="muted">' + esc(station.station_id) + ' · ' + esc(station.river || "river unavailable") + '</span><br><span class="muted">Checked ' + esc(time(station.last_checked_at_utc)) + '</span></td>' + cell("source") + cell("collector") + cell("history") + cell("forecast") + cell("model") + cell("thresholds") + '</tr>';
    }).join("");
    el("health-table").innerHTML = '<table class="health-table"><thead><tr><th>Station / last checked</th><th>MRC source</th><th>Collector</th><th>History</th><th>Forecast</th><th>Model</th><th>Thresholds</th></tr></thead><tbody>' + rows + '</tbody></table>';
  }
  function renderComparison() {
    const result = ui.comparison, chart = el("compare-chart");
    chart.replaceChildren();
    if (!result || !Array.isArray(result.stations)) {
      el("compare-warning").hidden = false;
      el("compare-warning").textContent = data.comparison_error || "Select one to six stations, then load a server-rendered comparison.";
      el("compare-summary").textContent = "Comparison not loaded.";
      el("compare-table").innerHTML = "";
      return;
    }
    el("compare-warning").hidden = false;
    el("compare-warning").textContent = result.warning + " Each station retains its source unit and gauge reference; no datum conversion is applied.";
    el("compare-summary").textContent = result.stations.length + " stations · checked " + time(result.server_time_utc);
    const series = result.stations;
    const observed = series.flatMap((item) => (item.history.points || []).map((point) => ({...point, station: item})));
    const forecasts = series.flatMap((item) => (item.forecast || []).filter((entry) => Date.parse(entry.target_at_utc) >= Date.now()).map((entry) => ({...entry, station: item})));
    const values = observed.map((point) => Number(point.water_level_m)).concat(forecasts.map((point) => Number(point.predicted_water_level_m))).filter(Number.isFinite);
    if (!observed.length) {
      const label = svgNode("text", {x: 450, y: 170, "text-anchor": "middle", class: "chart-axis-text"}); label.textContent = "No measurements fall in the selected window"; chart.append(label);
    } else {
      let low = Math.min(...values), high = Math.max(...values); if (high - low < .05) { low -= .05; high += .05; }
      const minX = Math.min(...observed.map((point) => Date.parse(point.measured_at_utc)));
      const maxX = Math.max(...observed.map((point) => Date.parse(point.measured_at_utc)).concat(forecasts.map((point) => Date.parse(point.target_at_utc))));
      const left = 55, right = 880, top = 18, bottom = 285, x = (value) => left + (Date.parse(value) - minX) / Math.max(1, maxX - minX) * (right - left), y = (value) => bottom - (Number(value) - low) / Math.max(.0001, high - low) * (bottom - top);
      for (let i = 0; i <= 4; i += 1) { const yy = top + (bottom - top) * i / 4; chart.append(svgNode("line", {x1: left, y1: yy, x2: right, y2: yy, class: "chart-gridline"})); const label = svgNode("text", {x: left - 8, y: yy + 3, "text-anchor": "end", class: "chart-axis-text"}); label.textContent = (high - (high - low) * i / 4).toFixed(2); chart.append(label); }
      series.forEach((item, index) => {
        const groups = new Map();
        (item.history.points || []).forEach((point) => { const key = Number(point.segment || 0); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(point); });
        groups.forEach((points) => chart.append(svgNode("path", {d: points.map((point, pointIndex) => (pointIndex ? "L" : "M") + x(point.measured_at_utc).toFixed(1) + " " + y(point.water_level_m).toFixed(1)).join(" "), fill: "none", stroke: colors[index % colors.length], "stroke-width": "2"})));
        const forecastItems = forecasts.filter((point) => point.station.station_id === item.station_id).sort((a, b) => Date.parse(a.target_at_utc) - Date.parse(b.target_at_utc));
        const points = (item.history.points || []).slice().sort((a, b) => Date.parse(a.measured_at_utc) - Date.parse(b.measured_at_utc));
        if (forecastItems.length && points.length) {
          const line = [{at: points[points.length - 1].measured_at_utc, level: points[points.length - 1].water_level_m}].concat(forecastItems.map((point) => ({at: point.target_at_utc, level: point.predicted_water_level_m})));
          chart.append(svgNode("path", {d: line.map((point, pointIndex) => (pointIndex ? "L" : "M") + x(point.at).toFixed(1) + " " + y(point.level).toFixed(1)).join(" "), class: "forecast-line", stroke: colors[index % colors.length]}));
        }
      });
    }
    el("compare-legend").innerHTML = series.map((item, index) => '<span><i style="border-color:' + colors[index % colors.length] + '"></i>' + esc((item.station || {}).name || item.station_id) + ' · ' + esc(item.unit || "unit unavailable") + ' · ' + esc(item.vertical_datum || "datum unavailable") + (item.vertical_datum_status === "VERIFIED_SOURCE" ? "" : " (not verified)") + '</span>').join("");
    const rows = series.map((item) => {
      const station = item.station || {}, measurement = station.latest_measurement || {}, historyItem = item.history || {};
      const forecastText = item.forecast_status === "READY" ? "Verified point horizons: " + (item.forecast || []).map((value) => horizons[Number(value.horizon_minutes)]).join(", ") : statusText(item.forecast_status);
      return '<tr><td>' + esc(station.name || item.station_id) + '<br><span class="muted">' + esc(item.station_id) + ' · ' + esc(station.river || "river unavailable") + '</span></td><td>' + (measurement.water_level_m == null ? "—" : Number(measurement.water_level_m).toFixed(3)) + ' ' + esc(item.unit || "") + '<br><span class="muted">' + esc(time(measurement.measured_at_utc)) + '<br>unit ' + esc(item.unit_metadata_available === false ? "not in telemetry; reference used" : "metadata status unavailable") + '</span></td><td>' + esc(item.vertical_datum || "Not verified") + '<br><span class="muted">' + esc(item.vertical_datum_status || "NOT_AVAILABLE") + '</span></td><td>' + esc(historyItem.status) + ' · ' + esc(historyItem.coverage_percent || 0) + '%<br><span class="muted">' + esc(historyItem.reason || (historyItem.gap_count || 0) + " gaps") + '</span></td><td>' + esc(forecastText) + '</td></tr>';
    }).join("");
    el("compare-table").innerHTML = '<table><thead><tr><th>Station</th><th>Latest observed</th><th>Vertical datum</th><th>History coverage</th><th>Project forecast</th></tr></thead><tbody>' + rows + '</tbody></table>';
    el("compare-export-csv").disabled = !series.length;
    el("compare-export-png").disabled = !series.length;
  }

  function csvCell(value) { return '"' + String(value == null ? "" : value).replace(/"/g, '""') + '"'; }
  function download(name, body, type) {
    const url = URL.createObjectURL(new Blob([body], {type}));
    const anchor = document.createElement("a"); anchor.href = url; anchor.download = name; document.body.append(anchor); anchor.click(); anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function exportRowsForHistory(station, historyItem) {
    const meta = station.observation_metadata || {};
    const common = [station.station_id, station.name, station.country, station.river, meta.unit || "m", meta.vertical_datum || station.vertical_datum || "", meta.unit_reference || "", meta.unit_present_in_telemetry === false ? "not in telemetry" : "not verified", meta.vertical_datum_status || "NOT_AVAILABLE"];
    const range = [historyItem.requested_start_utc, historyItem.requested_end_utc, historyItem.status];
    const rows = (historyItem.points || []).map((point) => ["OBSERVATION", ...common, point.measured_at_utc, "", "", point.water_level_m, "", "", point.received_at_utc, ...range]);
    (station.forecast || []).forEach((forecast) => rows.push(["PROJECT_FORECAST", ...common, "", forecast.target_at_utc, forecast.horizon_minutes, forecast.predicted_water_level_m, forecast.benchmark_status, forecast.model_version, forecast.generated_at_utc || station.forecast_generated_at_utc, ...range]));
    return rows;
  }
  function exportCsv(comparison) {
    const header = ["record_type", "station_id", "station_name", "country", "river", "unit", "vertical_datum", "unit_reference", "unit_metadata_status", "vertical_datum_status", "measured_at_utc", "target_at_utc", "horizon_minutes", "water_level", "forecast_status", "model_version", "received_or_generated_at_utc", "requested_window_start_utc", "requested_window_end_utc", "history_status"];
    let rows = [], label = ui.selectedId, period = ui.period;
    if (comparison && ui.comparison) {
      label = ui.comparison.stations.map((item) => item.station_id).join("-"); period = ui.comparePeriod;
      ui.comparison.stations.forEach((item) => rows.push(...exportRowsForHistory(item.station || {}, item.history || {})));
    } else {
      const station = ui.detail && ui.detail.station;
      if (!station) { showToast("Select a station before exporting."); return; }
      rows = exportRowsForHistory(station, ui.history || {});
    }
    if (!rows.length) { showToast("No observations or eligible research forecasts are available in this selection."); return; }
    const lines = [header, ...rows].map((row) => row.map(csvCell).join(","));
    const windowName = period === "custom" ? "custom-" + (ui.start || ui.compareStart) + "-" + (ui.end || ui.compareEnd) : period;
    download("mekong-" + label + "-" + windowName + ".csv", "\uFEFF" + lines.join("\r\n"), "text/csv;charset=utf-8");
  }
  function exportPng(svgId, filename) {
    const source = el(svgId);
    if (!source || !source.querySelector("path,circle")) { showToast("Load chart data before exporting the PNG."); return; }
    const copy = source.cloneNode(true); copy.setAttribute("xmlns", SVG_NS);
    const box = source.viewBox.baseVal, blob = new Blob([new XMLSerializer().serializeToString(copy)], {type: "image/svg+xml;charset=utf-8"}), url = URL.createObjectURL(blob), image = new Image();
    image.onload = () => {
      const canvas = document.createElement("canvas"); canvas.width = Math.max(900, Math.round(box.width * 2)); canvas.height = Math.max(500, Math.round(box.height * 2));
      const context = canvas.getContext("2d"); context.fillStyle = "#ffffff"; context.fillRect(0, 0, canvas.width, canvas.height); context.drawImage(image, 0, 0, canvas.width, canvas.height);
      canvas.toBlob((png) => { if (png) download(filename, png, "image/png"); else showToast("The chart image could not be exported."); URL.revokeObjectURL(url); }, "image/png");
    };
    image.onerror = () => { URL.revokeObjectURL(url); showToast("The chart image could not be exported."); };
    image.src = url;
  }
  function updateCustomControls() {
    const historyCustom = ui.period === "custom";
    if (el("history-start-label")) el("history-start-label").hidden = !historyCustom;
    if (el("history-end-label")) el("history-end-label").hidden = !historyCustom;
    const compareCustom = el("compare-period").value === "custom";
    document.querySelectorAll(".range-controls .custom-date").forEach((label) => { label.hidden = !compareCustom; });
  }
  function loadComparison() {
    const ids = Array.from(el("compare-stations").selectedOptions).map((option) => option.value);
    if (!ids.length || ids.length > 6 || new Set(ids).size !== ids.length) { showToast("Choose one to six distinct stations."); return; }
    const period = el("compare-period").value, start = el("compare-start").value, end = el("compare-end").value;
    if (period === "custom" && (!start || !end || start > end)) { showToast("Choose a valid custom start and end date."); return; }
    navigate({tab: "compare", stations: ids.join(","), compare_period: period, compare_start: period === "custom" ? start : null, compare_end: period === "custom" ? end : null});
  }
  function wire() {
    el("retry-button").addEventListener("click", () => location.reload());
    el("station-grid").addEventListener("click", (event) => {
      const link = event.target.closest("[data-station-id]");
      if (link && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) { event.preventDefault(); navigate({station_id: link.dataset.stationId, tab: "stations"}); }
    });
    el("station-map").addEventListener("click", (event) => { const marker = event.target.closest("[data-station-id]"); if (marker) navigate({station_id: marker.dataset.stationId, tab: "stations"}); });
    el("station-map").addEventListener("keydown", (event) => { const marker = event.target.closest("[data-station-id]"); if (marker && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); navigate({station_id: marker.dataset.stationId, tab: "stations"}); } });
    el("station-search").addEventListener("input", (event) => { ui.filters.search = event.target.value; syncFilterQuery(); renderStations(); });
    el("country-filter").addEventListener("change", (event) => { ui.filters.country = event.target.value; syncFilterQuery(); renderStations(); });
    el("river-filter").addEventListener("change", (event) => { ui.filters.river = event.target.value; syncFilterQuery(); renderStations(); });
    el("status-filter").addEventListener("change", (event) => { ui.filters.status = event.target.value; syncFilterQuery(); renderStations(); });
    el("station-detail").addEventListener("change", (event) => {
      if (event.target.id === "waterline-mode") drawSelectedLevel(selectedStation());
      if (event.target.id === "history-range") {
        const period = event.target.value;
        if (period === "custom") {
          const today = new Date().toISOString().slice(0, 10), previous = new Date(Date.now() - 2 * 86400000).toISOString().slice(0, 10);
          navigate({period, start: previous, end: today, station_id: ui.selectedId});
        } else navigate({period, start: null, end: null, station_id: ui.selectedId}, ["start", "end"]);
      }
      if (["history-start", "history-end"].includes(event.target.id)) {
        const start = el("history-start").value, end = el("history-end").value;
        if (start && end && start <= end) navigate({period: "custom", start, end, station_id: ui.selectedId});
      }
    });
    el("station-detail").addEventListener("click", (event) => {
      if (event.target.id === "detail-retry" || event.target.id === "history-retry") location.reload();
      if (event.target.id === "export-csv") exportCsv(false);
      if (event.target.id === "export-png") exportPng("history-chart", "mekong-" + ui.selectedId + "-" + ui.period + ".png");
    });
    el("compare-period").addEventListener("change", updateCustomControls);
    el("compare-load").addEventListener("click", loadComparison);
    el("compare-export-csv").addEventListener("click", () => exportCsv(true));
    el("compare-export-png").addEventListener("click", () => exportPng("compare-chart", "mekong-comparison-" + ui.compareIds.join("-") + "-" + ui.comparePeriod + ".png"));
    el("health-refresh").addEventListener("click", () => navigate({tab: "health"}));
    el("clear-alerts").addEventListener("click", () => { ui.alerts = []; ui.alertKeys.clear(); saveSession(); renderAlerts(); });
    document.querySelectorAll(".tab").forEach((button) => button.addEventListener("click", () => navigate({tab: button.dataset.panel})));
    window.addEventListener("offline", setOffline);
    window.addEventListener("online", () => location.reload());
    window.addEventListener("beforeunload", saveSession);
  }
  function renderTabs() {
    document.querySelectorAll(".tab").forEach((button) => {
      const active = button.dataset.panel === ui.tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
      const panel = el("panel-" + button.dataset.panel);
      panel.hidden = !active;
      panel.classList.toggle("active", active);
    });
  }
  function init() {
    loadSession();
    renderOptions();
    renderConnection();
    renderTabs();
    renderStations();
    renderDetail();
    renderComparison();
    renderHealth();
    renderAlerts();
    wire();
    updateCustomControls();
    const storedScroll = (() => { try { return Number(sessionStorage.getItem(sessionKey + ":scroll") || 0); } catch (_) { return 0; } })();
    if (storedScroll > 0) requestAnimationFrame(() => window.scrollTo(0, storedScroll));
    setInterval(() => {
      if (!navigator.onLine || document.hidden) return;
      try { sessionStorage.setItem(sessionKey + ":scroll", String(window.scrollY)); } catch (_) { /* optional scroll preservation */ }
      location.reload();
    }, 15000);
  }
  init();
})();
