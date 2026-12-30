/* Beltline Rail Map: a map, an address search, and transit trip options from OTP. */
(() => {
  "use strict";

  const cfg = window.BLR_CONFIG;
  const $ = (selector) => document.querySelector(selector);

  const state = {
    from: null, // { label, lat, lon }
    to: null,
    stations: [], // Beltline rail stops from data/beltline.geojson
    places: [], // the search index of the stations and of data/places.json
    show: { beltline: true, infill: true }, // the proposed rail that the map and the trips include
    itineraries: [],
    selected: -1,
    markers: {},
    planCounter: 0,
    epoch: 0, // goes up at each clear: work that started before a clear must not finish after it
    tripBounds: null, // the area of the selected trip on the map
    fitted: false, // the app set the map view, and the person did not move it since
    recent: [], // the trips that the app found, newest first: { from, to, removed }
  };

  const sheet = $("#sheet");
  const panel = $("#panel");
  // Below this width the panel is a card and a sheet on the map. style.css has
  // the same limit.
  const phone = window.matchMedia("(max-width: 719px)");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  // The phone layout only. folded: the card shows its short form. mapOnly: the
  // card and the sheet are out of view.
  const view = { folded: true, mapOnly: false };
  // The transitions of style.css have the same time.
  const MOTION = { duration: 220, easing: "ease-out" };
  const search = {}; // from, to: the place search of each field

  // ---------------------------------------------------------------- time

  // All times in the app are Atlanta times, also for a user in another zone.
  const partsFormat = new Intl.DateTimeFormat("en-CA", {
    timeZone: cfg.timeZone, hourCycle: "h23", timeZoneName: "longOffset",
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  const clockFormat = new Intl.DateTimeFormat("en-US", { timeZone: cfg.timeZone, hour: "numeric", minute: "2-digit" });

  function zoneParts(date) {
    const parts = {};
    for (const { type, value } of partsFormat.formatToParts(date)) parts[type] = value;
    // "GMT-05:00" -> "-05:00"; plain "GMT" is UTC.
    parts.offset = parts.timeZoneName.replace("GMT", "") || "+00:00";
    return parts;
  }

  /** ISO 8601 text with the Atlanta offset, the form that OTP expects. */
  function toOffsetIso(date) {
    const p = zoneParts(date);
    return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}${p.offset}`;
  }

  function toLocalInput(date) {
    const p = zoneParts(date);
    return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
  }

  /** Read a datetime-local value as an Atlanta wall-clock time. */
  function fromLocalInput(value) {
    const asUtc = new Date(`${value}:00Z`);
    const offset = zoneParts(asUtc).offset;
    const minutes = (offset[0] === "-" ? -1 : 1) * (Number(offset.slice(1, 3)) * 60 + Number(offset.slice(4, 6)));
    return new Date(asUtc.getTime() - minutes * 60000);
  }

  const clock = (iso) => clockFormat.format(new Date(iso));

  function duration(seconds) {
    const minutes = Math.max(1, Math.round(seconds / 60));
    return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  }

  function distance(metres) {
    const miles = metres / 1609.344;
    return miles < 0.1 ? `${Math.round(metres * 3.28084 / 10) * 10} ft` : `${miles.toFixed(1)} mi`;
  }

  // ---------------------------------------------------------------- text

  const KEEP_UPPER = new Set(["NE", "NW", "SE", "SW", "SEC", "MARTA", "GWCC", "CNN", "MLK", "II", "III"]);

  /** MARTA writes its stop names in capitals. Make them easier to read. */
  function tidy(name) {
    if (!name || name !== name.toUpperCase()) return name || "";
    return name
      .replace(/\s*@\s*/g, " at ")
      .toLowerCase()
      .replace(/[a-z0-9']+/g, (word) => {
        const upper = word.toUpperCase();
        if (KEEP_UPPER.has(upper)) return upper;
        return word === "at" ? word : word[0].toUpperCase() + word.slice(1);
      });
  }

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "class") node.className = value;
      else if (key === "style") node.style.cssText = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    for (const child of children.flat()) {
      if (child != null) node.append(child);
    }
    return node;
  }

  /** kind: "" for plain text, "busy" while a request runs, "error" for a failure. */
  function setStatus(text, kind = "") {
    const status = $("#status");
    status.textContent = text;
    status.classList.toggle("error", kind === "error");
    status.classList.toggle("busy", kind === "busy");
    $("#itineraries").classList.toggle("is-busy", kind === "busy");
    syncPage();
  }

  // ---------------------------------------------------------------- map

  // MapLibre needs WebGL. Without it the page has no map, but the address
  // search and the trip list still work, so map is null and each use checks it.
  function createMap() {
    try {
      const created = new maplibregl.Map({
        container: "map",
        style: cfg.mapStyle,
        center: cfg.center,
        zoom: cfg.zoom,
        attributionControl: { compact: true },
        // A screenshot tool reads the canvas after the frame ends, and WebGL
        // clears it by then. "?capture" keeps the picture, at a cost in speed.
        canvasContextAttributes: { preserveDrawingBuffer: new URLSearchParams(location.search).has("capture") },
      });
      created.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
      created.addControl(new maplibregl.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "top-right");
      return created;
    } catch (error) {
      console.warn("no map:", error.message);
      const box = $("#map");
      box.classList.add("no-map");
      box.replaceChildren(el("p", {}, "This browser cannot draw the map, because WebGL is off. Directions still work."));
      return null;
    }
  }
  const map = createMap();

  /** The height in px of the closed sheet: the handle, and the status or the title of the recent trips. */
  function sheetPeek() {
    if (sheet.classList.contains("has-recent")) {
      const head = $(".recent-head");
      return head.offsetTop + head.offsetHeight;
    }
    // 14: the space above the status in #results, and some space below it.
    return $("#results").offsetTop + $(".status-row").offsetHeight + 14;
  }

  /** The height in px of the part of the sheet that covers the map on a phone. */
  function sheetVisible() {
    if (view.mapOnly) return 0;
    return sheet.matches(".is-movable.is-closed") ? sheetPeek() : sheet.offsetHeight;
  }

  /**
   * The lower edge in px of the card in its short form. The phone layout uses
   * this edge also while the card is open: the open card is a layer above the
   * map, and it folds before the person looks at the map again.
   */
  function cardRest() {
    return panel.offsetTop + panel.offsetHeight - $("#trip-form").offsetHeight + $("#trip-row").offsetHeight;
  }

  /** Padding that keeps a fitted view clear of the card and of the sheet, which cover the map on a phone. */
  function viewPadding(margin) {
    if (!phone.matches) return { top: margin, right: margin, bottom: margin, left: margin };
    const edge = Math.min(margin, 24);
    const top = (view.mapOnly ? 0 : cardRest()) + edge;
    // 16: the space below the button that ends the view of only the map.
    const cover = view.mapOnly ? $("#map-only-exit").offsetHeight + 16 : sheetVisible();
    // MapLibre refuses a padding that leaves no room for the view.
    const bottom = Math.min(cover + edge, Math.max(window.innerHeight - top - 80, 0));
    // 44: the map buttons are at the right edge, below the card.
    return { top, right: edge + 44, bottom, left: edge };
  }

  const zoomScaled = (low, high) => ["interpolate", ["linear"], ["zoom"], 10, low, 15, high];
  // Two routes share each track. The Beltline Loop goes to one side of the
  // track line and the other route to the other side, so both stay visible.
  const side = ["match", ["get", "route_id"], "LOOP", 1, -1];

  const LAYERS = {
    beltline: ["blr-casing", "blr-routes", "blr-stops", "blr-stop-names"],
    infill: ["infill-stops", "infill-stop-names"],
  };
  const STOP_LAYERS = ["blr-stops", "infill-stops"];

  const dataReady = fetch("data/beltline.geojson").then((response) => response.json()).then((data) => {
    state.stations = data.features.filter((f) => f.properties.kind === "stop");
    // The key beside the Beltline switch takes its colours from the same data as the map.
    for (const { properties } of data.features) {
      if (properties.kind === "route") {
        document.documentElement.style.setProperty(`--route-${properties.route_id.toLowerCase()}`, properties.color);
      }
    }
    return data;
  });

  const mapReady = !map ? dataReady : new Promise((resolve) => map.on("load", resolve)).then(async () => {
    const data = await dataReady;
    const isRoute = ["==", ["get", "kind"], "route"];
    const isStop = ["==", ["get", "kind"], "stop"];
    const isInfill = ["==", ["get", "kind"], "infill"];
    const round = { "line-cap": "round", "line-join": "round" };

    map.addSource("beltline", { type: "geojson", data });
    map.addSource("trip", { type: "geojson", data: { type: "FeatureCollection", features: [] } });

    map.addLayer({
      id: "blr-casing", type: "line", source: "beltline", filter: isRoute, layout: round,
      paint: { "line-color": "#ffffff", "line-width": zoomScaled(5, 12), "line-opacity": 0.85 },
    });
    map.addLayer({
      id: "blr-routes", type: "line", source: "beltline", filter: isRoute, layout: round,
      paint: {
        "line-color": ["get", "color"],
        "line-width": zoomScaled(2, 4),
        "line-offset": ["interpolate", ["linear"], ["zoom"], 10, ["*", 1, side], 15, ["*", 2.4, side]],
      },
    });
    map.addLayer({
      id: "trip-casing", type: "line", source: "trip", layout: round,
      paint: { "line-color": "#ffffff", "line-width": zoomScaled(8, 12) },
    });
    map.addLayer({
      id: "trip-transit", type: "line", source: "trip", filter: ["==", ["get", "walk"], false], layout: round,
      paint: { "line-color": ["get", "color"], "line-width": zoomScaled(5, 8) },
    });
    map.addLayer({
      id: "trip-walk", type: "line", source: "trip", filter: ["==", ["get", "walk"], true], layout: round,
      paint: { "line-color": "#55607a", "line-width": zoomScaled(3, 5), "line-dasharray": [0.2, 1.8] },
    });
    // Below the Beltline stops and wider than them: three infill stations are at
    // the position of a Beltline stop, and there they show as a ring around it.
    map.addLayer({
      id: "infill-stops", type: "circle", source: "beltline", filter: isInfill,
      paint: {
        "circle-radius": zoomScaled(5, 11),
        "circle-color": "#ffffff",
        "circle-stroke-color": "#b3541e",
        "circle-stroke-width": zoomScaled(2, 3),
      },
    });
    map.addLayer({
      id: "blr-stops", type: "circle", source: "beltline", filter: isStop,
      paint: {
        "circle-radius": zoomScaled(2.5, 6),
        "circle-color": "#ffffff",
        "circle-stroke-color": "#14213d",
        "circle-stroke-width": zoomScaled(1, 2),
      },
    });
    const stopNames = (id, filter, color, offset) => map.addLayer({
      id, type: "symbol", source: "beltline", filter, minzoom: 12.6,
      layout: {
        "text-field": ["get", "name"],
        "text-font": [cfg.mapFont],
        "text-size": 11.5,
        "text-anchor": "top",
        "text-offset": [0, offset],
        "text-max-width": 9,
      },
      paint: { "text-color": color, "text-halo-color": "#ffffff", "text-halo-width": 1.6 },
    });
    stopNames("infill-stop-names", isInfill, "#8a3d12", 1.1);
    stopNames("blr-stop-names", isStop, "#14213d", 0.7);
    showLayers();

    if (!state.from && !state.to) fitNetwork(false);

    map.on("mouseenter", STOP_LAYERS, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", STOP_LAYERS, () => { map.getCanvas().style.cursor = ""; });
    map.on("movestart", (event) => {
      if (event.originalEvent) state.fitted = false; // a move by the person, not by the app
    });

    // On a phone the open credit covers a large part of the map. MapLibre
    // closes it at the first drag of the map. The attribution guidelines of
    // the OpenStreetMap Foundation also permit this after five seconds. The
    // "i" button opens the credit again.
    setTimeout(() => {
      if (phone.matches) document.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
    }, 5000);
  });

  /** Show all Beltline stops. Call it after mapReady. */
  function fitNetwork(animate) {
    const network = new maplibregl.LngLatBounds();
    state.stations.forEach((f) => network.extend(f.geometry.coordinates));
    map.fitBounds(network, { padding: viewPadding(30), animate });
    state.fitted = true;
  }

  function fitTrip() {
    if (!map || !state.tripBounds) return;
    map.fitBounds(state.tripBounds, { padding: viewPadding(50), maxZoom: 15, duration: 600 });
    state.fitted = true;
  }

  /** Show the trip, or the network, in the part of the map that is free now, unless the person moved the map. */
  function refit() {
    if (!map || !state.fitted) return;
    if (state.tripBounds) fitTrip();
    else fitNetwork(true);
  }

  function showLayers() {
    for (const [name, layers] of Object.entries(LAYERS)) {
      for (const layer of layers) map.setLayoutProperty(layer, "visibility", state.show[name] ? "visible" : "none");
    }
  }

  let popup = null;
  // The last press on the page put the open card or the panel of the switches
  // away. If that press was a tap on the map, it does not also choose a point.
  let putAway = false;

  function openPopup(lngLat, title, sub) {
    popup?.remove();
    const place = { label: title, lat: lngLat.lat, lon: lngLat.lng };
    const choose = (which) => () => {
      popup.remove();
      setEndpoint(which, place);
    };
    const body = el("div", {},
      el("p", { class: "popup-title" }, title),
      sub ? el("p", { class: "popup-sub" }, sub) : null,
      el("div", { class: "popup-actions" },
        el("button", { type: "button", onclick: choose("from") }, "Start here"),
        el("button", { type: "button", onclick: choose("to") }, "End here")));
    popup = new maplibregl.Popup({ closeButton: false, maxWidth: "260px" }).setLngLat(lngLat).setDOMContent(body).addTo(map);
    return place;
  }

  map?.on("click", async (event) => {
    if (putAway) return;
    await mapReady;
    const stop = map.queryRenderedFeatures(event.point, { layers: STOP_LAYERS })[0];
    if (stop) {
      const [lon, lat] = stop.geometry.coordinates;
      openPopup({ lng: lon, lat }, `${stop.properties.name} station`, stop.properties.kind === "infill" ? "Proposed MARTA infill station" : `Proposed stop. ${stop.properties.routes}`);
      return;
    }
    const place = openPopup(event.lngLat, "Point on the map", `${event.lngLat.lat.toFixed(5)}, ${event.lngLat.lng.toFixed(5)}`);
    const name = await reverseGeocode(event.lngLat.lat, event.lngLat.lng);
    if (name && popup?.isOpen()) {
      place.label = name;
      popup.getElement().querySelector(".popup-title").textContent = name;
    }
  });

  // ---------------------------------------------------------------- address search

  async function askSearch(url, body, signal) {
    // POST, because the text of a search must not get into the log of a proxy.
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    if (!response.ok) throw new Error(`address search: HTTP ${response.status}`);
    return response.json(); // { places, exact }
  }

  const geocode = (text, signal) => askSearch(cfg.searchUrl, { text: Array.from(text).slice(0, 200).join("") }, signal);

  async function reverseGeocode(lat, lon) {
    try {
      const [place] = (await askSearch(cfg.reverseUrl, { lat, lon })).places;
      return place ? place.label : null;
    } catch {
      return null;
    }
  }

  const placesReady = Promise.all([
    dataReady,
    fetch("data/places.json").then((response) => response.json()),
  ]).then(([, rows]) => {
    const stations = state.stations.map((f) => ({
      label: `${f.properties.name} station`,
      sub: `Proposed Beltline rail stop. ${f.properties.routes}`,
      lat: f.geometry.coordinates[1],
      lon: f.geometry.coordinates[0],
      beltline: true,
    }));
    const places = rows.map(([label, sub, lat, lon, minor, ...aliases]) => ({ label, sub, lat, lon, minor: Boolean(minor), aliases }));
    state.places = BLR_PLACES.index([...stations, ...places]);
  }).catch((error) => console.warn("place list:", error));

  const searchable = () => (state.show.beltline ? state.places : state.places.filter((entry) => !entry.place.beltline));

  const LOCAL_LIMIT = 5;
  const ADDRESS_WAIT = 150; // milliseconds without a key before the app asks the server
  const addressCache = new Map(); // typed text -> answer of the address search

  function samePlace(a, b) {
    const north = (a.lat - b.lat) * 111000;
    const east = (a.lon - b.lon) * 111000 * Math.cos(a.lat * Math.PI / 180);
    return BLR_PLACES.fold(a.label) === BLR_PLACES.fold(b.label) && Math.hypot(north, east) < 2000;
  }

  function attachSearch(which) {
    const input = $(`#${which}`);
    const list = $(`#${which}-list`);
    let options = [];
    let addresses = [];
    let note = "";
    let active = -1;
    let timer = null;
    let request = null;

    const close = () => {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      active = -1;
    };

    const render = () => {
      list.replaceChildren(...options.map((option, i) =>
        el("li", { role: "option", "aria-selected": String(i === active), onmousedown: (e) => { e.preventDefault(); pick(i); } },
          el("span", { class: "place-name" }, option.label), option.sub ? el("small", {}, option.sub) : null)));
      if (note) list.append(el("li", { class: "note", role: "presentation", onmousedown: (e) => e.preventDefault() }, note));
      list.hidden = !options.length && !note;
      input.setAttribute("aria-expanded", String(!list.hidden));
      if (list.hidden) return;
      // The keyboard of a phone covers the lower part of the page: end the list above it.
      const room = (window.visualViewport?.height || window.innerHeight) - input.getBoundingClientRect().bottom - 16;
      list.style.maxHeight = `${Math.max(120, Math.min(320, room))}px`;
      list.children[active]?.scrollIntoView({ block: "nearest" });
    };

    const stop = () => {
      clearTimeout(timer);
      request?.abort();
    };

    const pick = (i) => {
      const option = options[i];
      if (!option) return;
      stop();
      close();
      setEndpoint(which, option);
    };

    // guesses: also show the places of the app's own list that match only with
    // typing errors. The server can have an exact match: "kroger" is not "rogers".
    const show = (text, message, guesses) => {
      const own = BLR_PLACES.search(searchable(), text, LOCAL_LIMIT);
      const local = own.exact || guesses ? own.places : [];
      options = [...local, ...addresses.filter((a) => !local.some((p) => samePlace(a, p)))];
      note = message;
      render();
    };

    const searchAddresses = async (text) => {
      const mine = request = new AbortController();
      let message = "";
      let guesses = true;
      try {
        const found = addressCache.get(text) || await geocode(text, mine.signal);
        addressCache.set(text, found);
        if (mine.signal.aborted) return;
        addresses = found.places;
        guesses = !found.exact;
      } catch (error) {
        if (mine.signal.aborted) return;
        console.warn(error);
        message = "The address search did not answer. Only stations and well-known places are in this list.";
      }
      const chosen = options[active];
      show(text, message, guesses);
      if (!options.length && !note) {
        note = "No place found.";
        render();
      }
      active = options.indexOf(chosen);
      if (active >= 0) render();
      if (document.activeElement !== input) close();
    };

    input.addEventListener("input", () => {
      state[which] = null; // the text no longer matches the chosen place
      syncPage();
      stop();
      active = -1;
      const text = input.value.trim();
      if (text.length < 2) {
        options = [];
        addresses = [];
        note = "";
        render();
        return;
      }
      // Keep the earlier addresses that still match, so that the list does
      // not empty at each key.
      addresses = BLR_PLACES.search(BLR_PLACES.index(addresses), text, addresses.length).places;
      if (text.length < 3) {
        show(text, "", false);
        return;
      }
      show(text, "Searching for addresses…", false);
      timer = setTimeout(() => searchAddresses(text), addressCache.has(text) ? 0 : ADDRESS_WAIT);
    });

    // New text replaces a chosen place, as in the address bar of a browser.
    input.addEventListener("mousedown", (event) => {
      // The default action puts the caret at the pointer, which undoes the selection.
      if (state[which] && document.activeElement !== input) {
        event.preventDefault();
        input.focus();
      }
    });
    input.addEventListener("focus", () => {
      if (state[which]) input.select();
      else if (options.length || note) render();
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (!options.length) return;
        event.preventDefault();
        active = event.key === "ArrowUp" && active < 0
          ? options.length - 1
          : (active + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
        render();
      } else if (event.key === "Enter" && !list.hidden && options.length) {
        event.preventDefault();
        pick(Math.max(active, 0));
      } else if (event.key === "Escape") {
        close();
      }
    });
    input.addEventListener("blur", () => setTimeout(() => {
      if (document.activeElement !== input) close();
    }, 120));

    return {
      /** Drop the results and stop a request in progress, for a field that the app empties. */
      reset() {
        stop();
        options = [];
        addresses = [];
        note = "";
        close();
      },
    };
  }

  // ---------------------------------------------------------------- endpoints

  function setEndpoint(which, place, { replan = true } = {}) {
    state[which] = place;
    $(`#${which}`).value = place.label;
    if (map && !state.markers[which]) {
      const pin = el("div", { class: `map-pin ${which}` }, which === "from" ? "A" : "B");
      const marker = new maplibregl.Marker({ element: pin, draggable: true });
      marker.on("dragend", async () => {
        const { epoch } = state;
        const { lat, lng } = marker.getLngLat();
        const label = (await reverseGeocode(lat, lng)) || `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
        // A clear during the lookup removed this marker. Do not set the end again.
        if (epoch === state.epoch) setEndpoint(which, { label, lat, lon: lng });
      });
      state.markers[which] = marker;
    }
    state.markers[which]?.setLngLat([place.lon, place.lat]).addTo(map);
    syncPage();
    if (replan && state.from && state.to) {
      // The trip is complete. The person looks at the trip options next.
      setFolded(true);
      plan();
    }
  }

  $("#swap").addEventListener("click", () => {
    const { from, to } = state;
    for (const which of ["from", "to"]) {
      state[which] = null;
      $(`#${which}`).value = "";
      state.markers[which]?.remove();
    }
    if (to) setEndpoint("from", to, { replan: false });
    if (from) setEndpoint("to", from, { replan: false });
    syncPage();
    if (state.from && state.to) plan();
  });

  // ---------------------------------------------------------------- trip plan

  // The app sends a start, an end, and a time. scripts/plan_filter.py puts them
  // into the query that OTP answers (PLAN_QUERY). The code below reads the
  // fields of that query, so change both files together.

  const ROUTING_MESSAGES = {
    OUTSIDE_BOUNDS: "The start or the end is outside the area that this app covers.",
    LOCATION_NOT_FOUND: "No street is near the start or the end.",
    NO_TRANSIT_CONNECTION: "No transit trip connects these two places.",
    NO_TRANSIT_CONNECTION_IN_SEARCH_WINDOW: "No transit trip leaves near that time. Try a different time.",
    WALKING_BETTER_THAN_TRANSIT: "These two places are close. A walk is faster than transit.",
    NO_STOPS_IN_RANGE: "No transit stop is near the start or the end.",
    OUTSIDE_SERVICE_PERIOD: "The timetable does not cover that date.",
  };

  /** Decode an encoded polyline (precision 5) to [lon, lat] pairs. */
  function decodePolyline(text) {
    const points = [];
    let i = 0, lat = 0, lon = 0;
    const next = () => {
      let result = 0, shift = 0, byte;
      do {
        byte = text.charCodeAt(i++) - 63;
        result |= (byte & 31) << shift;
        shift += 5;
      } while (byte >= 32);
      return result & 1 ? ~(result >> 1) : result >> 1;
    };
    while (i < text.length) {
      lat += next();
      lon += next();
      points.push([lon / 1e5, lat / 1e5]);
    }
    return points;
  }

  const isBeltline = (leg) => Boolean(leg.route?.gtfsId.startsWith(`${cfg.beltlineFeedId}:`));

  function routeName(leg) {
    const { shortName, longName } = leg.route;
    if (isBeltline(leg)) return longName;
    // MARTA rail lines have a colour as the short name.
    if (leg.mode === "SUBWAY") return `${tidy(shortName)} Line`;
    if (leg.mode === "BUS" && shortName) return `Bus ${shortName}`;
    return tidy(shortName || longName);
  }

  /** Turn an OTP itinerary into what the page shows. */
  function normalize(node) {
    const legs = [];
    for (const raw of node.legs) {
      const leg = {
        ...raw,
        line: decodePolyline(raw.legGeometry?.points || ""),
        startTime: raw.start.scheduledTime,
        endTime: raw.end.scheduledTime,
      };
      const previous = legs[legs.length - 1];
      // The rider stays on the same train through its terminal: show one leg.
      if (raw.interlineWithPreviousLeg && previous?.route?.gtfsId === raw.route?.gtfsId) {
        previous.to = leg.to;
        previous.endTime = leg.endTime;
        previous.duration = (new Date(leg.endTime) - new Date(previous.startTime)) / 1000;
        previous.distance += leg.distance;
        previous.line = previous.line.concat(leg.line);
      } else {
        legs.push(leg);
      }
    }
    return { ...node, legs, usesBeltline: legs.some(isBeltline) };
  }

  async function plan() {
    const { from, to } = state;
    if (!from || !to) return;
    const counter = ++state.planCounter;
    const when = whenMode() === "at" && $("#when-time").value
      ? fromLocalInput($("#when-time").value)
      : new Date();
    // The plan filter refuses a label of more than 200 characters. Array.from
    // makes the cut between characters, also for a character of two code units.
    const place = (p) => ({ label: Array.from(String(p.label)).slice(0, 200).join(""), lat: p.lat, lon: p.lon });

    $("#retry").hidden = true;
    // The answer shows in the sheet.
    setMapOnly(false);
    setStatus("Looking for trips…", "busy");
    try {
      const response = await fetch(cfg.planUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ from: place(from), to: place(to), time: toOffsetIso(when), ...state.show }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const result = await response.json();
      if (counter !== state.planCounter) return; // a newer request replaced this one
      if (result.errors?.length) throw new Error(result.errors[0].message);

      const { edges, routingErrors } = result.data.planConnection;
      state.itineraries = edges.map((edge) => normalize(edge.node));
      // A shared link can open with a switch off: say here which rail the trips leave out.
      const off = [state.show.beltline ? null : "Beltline rail", state.show.infill ? null : "infill stations"].filter(Boolean);
      const without = off.length ? ` Without ${off.join(" or ")}.` : "";
      if (!state.itineraries.length) {
        const code = routingErrors[0]?.code;
        setStatus((ROUTING_MESSAGES[code] || "No trip found for these two places.") + without, "error");
      } else {
        const count = state.itineraries.length;
        setStatus(`${count} trip ${count === 1 ? "option" : "options"}, leaving after ${clock(when)}.${without}`);
        remember(from, to);
      }
      renderItineraries();
      select(state.itineraries.length ? 0 : -1);
      writeHash();
    } catch (error) {
      if (counter !== state.planCounter) return;
      console.error(error);
      state.itineraries = [];
      renderItineraries();
      select(-1);
      setStatus(`The trip planner did not answer (${error.message}).`, "error");
      // The same request can succeed later: the plan filter refuses requests while OTP is busy.
      $("#retry").hidden = false;
    }
  }

  // Relative luminance and contrast ratio of sRGB colours, as WCAG 2.2 defines
  // them. A colour is six hex digits.
  function luminance(hex) {
    const [r, g, b] = [0, 2, 4].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }

  function contrast(a, b) {
    const [low, high] = [luminance(a), luminance(b)].sort((x, y) => x - y);
    return (high + 0.05) / (low + 0.05);
  }

  function textOn(fill, given) {
    // The MARTA feed gives black text for each route, also on a dark colour.
    // 4.5 is the minimum of WCAG for text.
    if (given && contrast(fill, given) >= 4.5) return given;
    return contrast(fill, "ffffff") >= contrast(fill, "000000") ? "ffffff" : "000000";
  }

  function chip(leg) {
    if (!leg.transitLeg) return el("span", { class: "chip chip-walk" }, `Walk ${duration(leg.duration)}`);
    const fill = leg.route.color || "55607a";
    return el("span", { class: "chip", style: `background:#${fill};color:#${textOn(fill, leg.route.textColor)}` }, routeName(leg));
  }

  function renderItineraries() {
    const had = sheet.classList.contains("has-trips");
    $("#itineraries").replaceChildren(...state.itineraries.map((itinerary, i) => {
      const chips = [];
      itinerary.legs.forEach((leg, j) => {
        chips.push(j ? el("span", { class: "chip-step" }, el("span", { class: "chip-sep", "aria-hidden": "true" }, "›"), chip(leg)) : chip(leg));
      });
      const transfers = itinerary.numberOfTransfers;
      const meta = [
        transfers === 0 ? "No transfer" : `${transfers} ${transfers === 1 ? "transfer" : "transfers"}`,
        `${distance(itinerary.walkDistance)} walk`,
      ].join(" · ");
      const id = `trip-${i}`;
      // A radio button and its label: one option is always selected, and the
      // arrow keys move between the options.
      const card = el("div", { class: "trip" },
        el("input", {
          type: "radio", name: "trip", id, class: "trip-radio",
          onchange: () => {
            select(i);
            // The steps of the option that was open close, which moves this
            // one. If a part of it is out of view, put its first line at the
            // top of the list: scrollIntoView can hide that line of a tall card.
            const list = $("#results");
            const box = list.getBoundingClientRect();
            const own = card.getBoundingClientRect();
            if (own.top < box.top || own.bottom > box.bottom) list.scrollTop += own.top - box.top - 8;
          },
        }),
        el("label", { for: id, class: "trip-head" },
          el("span", { class: "trip-top" },
            el("span", {}, `${clock(itinerary.start)} – ${clock(itinerary.end)}`),
            el("span", { class: "trip-dur" }, duration(itinerary.duration))),
          el("span", { class: "chips" }, chips),
          el("span", { class: "trip-meta" }, meta),
          itinerary.usesBeltline ? el("span", { class: "tag" }, "Uses Beltline Rail 😍") : null),
        el("div", { class: "trip-steps" }, steps(itinerary)));
      return card;
    }));
    // New trip options open the sheet. A later answer keeps the position that the person chose.
    if (!had && state.itineraries.length) sheet.classList.remove("is-closed");
    $("#results").scrollTop = 0;
    syncPage();
  }

  function agencyName(leg) {
    const name = leg.route.agency?.name || "";
    // The agency name of the Beltline feed ends with a note in parentheses,
    // "(proposed, not in service)", for other readers of the feed. In the
    // steps, the "Proposed" tag says it.
    return isBeltline(leg) ? name.replace(/\s*\([^)]*\)$/, "") : name;
  }

  function steps(itinerary) {
    const row = (kind, time, color, body) => el("li", { class: `step ${kind}` },
      el("span", { class: "step-time" }, clock(time)),
      el("span", { class: "step-line", "aria-hidden": "true", style: color ? `background:#${color}` : "" }),
      el("div", { class: "step-body" }, body));
    const rows = itinerary.legs.map((leg) => (leg.transitLeg
      ? row("step-transit", leg.startTime, leg.route.color || "55607a", [
        el("p", {}, chip(leg), " ", isBeltline(leg) ? el("span", { class: "tag" }, "Proposed") : null),
        el("p", { class: "step-title" }, `Board at ${tidy(leg.from.name)}`),
        // A trip can have no headsign.
        el("p", { class: "sub" }, [tidy(leg.headsign || ""), duration(leg.duration), agencyName(leg)].filter(Boolean).join(" · ")),
        el("p", {}, `Get off at ${tidy(leg.to.name)} at ${clock(leg.endTime)}`),
      ])
      : row("step-walk", leg.startTime, "", [
        el("p", { class: "step-title" }, `Walk to ${tidy(leg.to.name)}`),
        el("p", { class: "sub" }, `${duration(leg.duration)} · ${distance(leg.distance)}`),
      ])));
    rows.push(row("step-end", itinerary.end, "", el("p", { class: "step-title" }, `Arrive at ${state.to?.label || "the end"}`)));
    return el("ol", { class: "steps", "aria-label": "Steps" }, rows);
  }

  async function select(index) {
    state.selected = index;
    document.querySelectorAll(".trip").forEach((card, i) => {
      card.classList.toggle("is-selected", i === index);
      card.querySelector(".trip-radio").checked = i === index;
    });
    const itinerary = state.itineraries[index];
    state.tripBounds = null;
    await mapReady;
    if (!map) return;
    const features = (itinerary?.legs || []).filter((leg) => leg.line.length > 1).map((leg) => ({
      type: "Feature",
      properties: { walk: !leg.transitLeg, color: `#${leg.route?.color || "55607a"}` },
      geometry: { type: "LineString", coordinates: leg.line },
    }));
    map.getSource("trip").setData({ type: "FeatureCollection", features });
    // The selected trip must stand out from the network behind it.
    map.setPaintProperty("blr-routes", "line-opacity", itinerary ? 0.35 : 1);
    if (!itinerary) return;

    const bounds = new maplibregl.LngLatBounds();
    features.forEach((f) => f.geometry.coordinates.forEach((c) => bounds.extend(c)));
    if (bounds.isEmpty()) return;
    state.tripBounds = bounds;
    fitTrip();
  }

  // ---------------------------------------------------------------- recent trips

  // The list is in the storage of the browser only: no server gets it. An entry
  // has no time and no switch state, because a repeated trip uses the ones that
  // the page shows.
  const RECENT_KEY = "blr-recent-trips";
  const RECENT_LIMIT = 10;

  function readRecent() {
    const isPlace = (p) => typeof p?.label === "string" && Number.isFinite(p.lat) && Number.isFinite(p.lon);
    try {
      const saved = JSON.parse(localStorage.getItem(RECENT_KEY));
      return Array.isArray(saved) ? saved.filter((t) => isPlace(t?.from) && isPlace(t?.to)).slice(0, RECENT_LIMIT) : [];
    } catch {
      return []; // the browser blocks the storage, or the text is not JSON
    }
  }

  function saveRecent() {
    const trips = state.recent.filter((trip) => !trip.removed).map(({ from, to }) => ({ from, to }));
    try {
      if (trips.length) localStorage.setItem(RECENT_KEY, JSON.stringify(trips));
      else localStorage.removeItem(RECENT_KEY);
    } catch (error) {
      console.warn("recent trips:", error.message); // the list still works until the page closes
    }
  }

  function remember(from, to) {
    const place = ({ label, lat, lon }) => ({ label, lat, lon });
    const others = state.recent.filter((trip) => !trip.removed && !(samePlace(trip.from, from) && samePlace(trip.to, to)));
    state.recent = [{ from: place(from), to: place(to) }, ...others].slice(0, RECENT_LIMIT);
    saveRecent();
    renderRecent();
  }

  function repeatTrip({ from, to }) {
    popup?.remove();
    setEndpoint("from", from, { replan: false });
    setEndpoint("to", to);
    // The list hides itself, so the focus needs a new place: the trip options come here.
    $("#results").focus();
  }

  /** Remove trips or put them back. A removed trip keeps its row, with an "Undo" button, until the list hides. */
  function setRemoved(trips, removed) {
    for (const trip of trips) trip.removed = removed;
    saveRecent();
    renderRecent();
    syncPage();
  }

  function renderRecent() {
    const focusRow = (i, selector) => $("#recent-list").children[i]?.querySelector(selector)?.focus();
    const undoRow = (text, name, undo) => el("li", { class: "recent-removed" },
      el("span", {}, text),
      el("button", { type: "button", class: "quiet", "aria-label": `Undo: ${name}`, onclick: undo }, "Undo"));

    const kept = state.recent.filter((trip) => !trip.removed);
    const cleared = state.recent.filter((trip) => trip.removed === "all");
    if (cleared.length) {
      $("#recent-list").replaceChildren(undoRow("All recent trips removed.", "put back all recent trips", () => {
        setRemoved(cleared, false);
        focusRow(0, ".recent-trip");
      }));
    } else {
      $("#recent-list").replaceChildren(...state.recent.map((trip, i) => {
        const name = `the trip from ${trip.from.label} to ${trip.to.label}`;
        if (trip.removed) {
          return undoRow("Trip removed.", `put back ${name}`, () => {
            setRemoved([trip], false);
            focusRow(i, ".recent-trip");
          });
        }
        const remove = el("button", {
          type: "button", class: "recent-remove", title: "Remove", "aria-label": `Remove ${name}`,
          onclick: () => {
            setRemoved([trip], true);
            focusRow(i, "button");
          },
        });
        remove.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';
        return el("li", {},
          el("button", { type: "button", class: "recent-trip", onclick: () => repeatTrip(trip) },
            el("span", { class: "place-name" }, trip.to.label), " ",
            el("small", {}, `From ${trip.from.label}`)),
          remove);
      }));
    }
    $("#recent-clear").disabled = !kept.length;
  }

  $("#recent-clear").addEventListener("click", () => {
    // A trip that was removed before keeps no row: only the last action has an undo.
    state.recent = state.recent.filter((trip) => !trip.removed);
    setRemoved(state.recent, "all");
    $("#recent-list button").focus();
  });

  // A second tab of the app changed the list.
  window.addEventListener("storage", (event) => {
    if (event.key !== RECENT_KEY && event.key !== null) return;
    state.recent = readRecent();
    renderRecent();
    syncPage();
  });

  // ---------------------------------------------------------------- page state

  // The address bar holds the trip, so a reload or a shared link shows it again.
  function writeHash() {
    const part = (p) => `${p.lat.toFixed(5)},${p.lon.toFixed(5)},${encodeURIComponent(p.label)}`;
    const params = [];
    if (state.from) params.push(`from=${part(state.from)}`);
    if (state.to) params.push(`to=${part(state.to)}`);
    if (whenMode() === "at" && $("#when-time").value) params.push(`time=${$("#when-time").value}`);
    for (const [name, on] of Object.entries(state.show)) if (!on) params.push(`${name}=0`);
    history.replaceState(null, "", params.length ? `#${params.join("&")}` : location.pathname + location.search);
  }

  function readHash() {
    const params = new URLSearchParams(location.hash.slice(1));
    const part = (text) => {
      const [lat, lon, ...label] = (text || "").split(",");
      if (!Number.isFinite(Number(lat)) || !Number.isFinite(Number(lon)) || !text) return null;
      return { lat: Number(lat), lon: Number(lon), label: decodeURIComponent(label.join(",")) || `${lat}, ${lon}` };
    };
    const from = part(params.get("from"));
    const to = part(params.get("to"));
    if (/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(params.get("time") || "")) setWhen("at", params.get("time"));
    for (const name of Object.keys(state.show)) setShown(name, params.get(name) !== "0");
    if (from) setEndpoint("from", from, { replan: false });
    if (to) setEndpoint("to", to, { replan: false });
    if (from && to) plan();
  }

  function setShown(name, on) {
    state.show[name] = on;
    $(`#show-${name}`).checked = on;
  }

  for (const name of Object.keys(state.show)) {
    $(`#show-${name}`).addEventListener("change", async (event) => {
      setShown(name, event.target.checked);
      popup?.remove();
      if (state.from && state.to) plan();
      await mapReady;
      if (map) showLayers();
    });
  }

  // ---------------------------------------------------------------- departure time

  const whenMode = () => document.querySelector('input[name="when"]:checked').value;

  /** mode: "now" or "at". time: a datetime-local value, for "at" only. */
  function setWhen(mode, time) {
    document.querySelector(`input[name="when"][value="${mode}"]`).checked = true;
    const input = $("#when-time");
    $("#when-at").hidden = mode !== "at";
    if (mode === "at") input.value = time || input.value || toLocalInput(new Date());
  }

  let whenTimer = null;

  for (const radio of document.querySelectorAll('input[name="when"]')) {
    radio.addEventListener("change", () => {
      setWhen(whenMode());
      syncPage();
      if (state.from && state.to) plan();
    });
  }

  $("#when-time").addEventListener("change", () => {
    // The field reports each part of the date that changes. Wait for a pause,
    // so that one new time makes one request.
    clearTimeout(whenTimer);
    whenTimer = setTimeout(() => {
      if (state.from && state.to) plan();
    }, 500);
  });

  $("#trip-form").addEventListener("submit", (event) => {
    event.preventDefault();
    plan();
  });

  $("#retry").addEventListener("click", () => plan());

  // ---------------------------------------------------------------- page layout

  const handle = $("#sheet-handle");
  const foldButton = $("#fold");
  const layersPanel = $("#layers");
  const exitButton = $("#map-only-exit");
  let lastVisible = 0; // the result of sheetVisible() at the last syncPage(), or 0 for "do not compare"
  let lastClosed = false;

  /** Bring the hint, the Clear button, the short form of the card, and the layout values up to date with the state. */
  function syncPage() {
    const typed = (which) => !state[which] && $(`#${which}`).value.trim();
    let hint = "";
    if (!state.itineraries.length && !$("#status").textContent) {
      if (typed("from")) hint = "Choose the start from the list of places.";
      else if (typed("to")) hint = "Choose the end from the list of places.";
      else if (!state.from && !state.to) hint = `Choose a start and an end. ${map ? "Search above, or tap the map." : "Search above."}`;
      else if (!state.to) hint = "Now choose the end.";
      else if (!state.from) hint = "Now choose the start.";
    }
    $("#hint").textContent = hint;
    $("#hint").hidden = !hint;

    $("#clear").hidden = !(state.from || state.to || $("#from").value || $("#to").value
      || whenMode() === "at" || state.itineraries.length || $("#status").textContent);

    for (const which of ["from", "to"]) {
      const name = which === "from" ? "Start" : "End";
      const text = $(`#${which}`).value.trim();
      const button = $(`#row-${which}`);
      button.querySelector(".trip-end-text").textContent = text || name;
      button.classList.toggle("is-chosen", Boolean(state[which]));
      button.setAttribute("aria-label", text ? `${name}: ${text}` : `Choose the ${name.toLowerCase()}`);
    }

    const hasTrips = state.itineraries.length > 0;
    // The recent trips take the place of the trip options while the trip is empty.
    const hasRecent = state.recent.length > 0 && !hasTrips && !$("#status").textContent
      && !state.from && !state.to && !$("#from").value && !$("#to").value;
    if (!hasRecent && state.recent.some((trip) => trip.removed)) {
      state.recent = state.recent.filter((trip) => !trip.removed);
      renderRecent();
    }
    $("#recent").hidden = !hasRecent;

    const movable = hasTrips || hasRecent;
    sheet.classList.toggle("has-trips", hasTrips);
    sheet.classList.toggle("has-recent", hasRecent);
    sheet.classList.toggle("is-movable", movable);
    handle.hidden = !movable;
    $("#sheet-handle span").textContent = hasRecent ? "Recent trips" : "Trip options";
    const closed = phone.matches && sheet.matches(".is-movable.is-closed");
    handle.setAttribute("aria-expanded", String(!closed));
    // The closed sheet keeps the list below the screen: the focus must not go there.
    $("#itineraries").inert = closed;
    $("#recent-list").inert = closed;
    // The undo of this button is in the list, so it needs the open sheet.
    $("#recent-clear").hidden = closed;

    exitButton.querySelector("span").textContent = hasTrips ? "Show trip options" : "Plan a trip";

    // style.css places the sheet and the map buttons with these values.
    if (movable) sheet.style.setProperty("--sheet-peek", `${sheetPeek()}px`);
    const root = document.documentElement.style;
    const visible = Math.round(sheetVisible());
    if (phone.matches) root.setProperty("--panel-bottom", `${Math.round(cardRest())}px`);
    root.setProperty("--sheet-visible", `${visible}px`);

    // A sheet that gets higher moves up to its new height: it does not jump.
    // A change of position has its own transition in style.css.
    if (phone.matches && lastVisible && visible > lastVisible && !closed && !lastClosed && !view.mapOnly
      && !reducedMotion.matches && sheet.animate) {
      sheet.animate([{ transform: `translateY(${visible - lastVisible}px)` }, { transform: "translateY(0)" }], MOTION);
    }
    lastVisible = phone.matches && !view.mapOnly ? visible : 0;
    lastClosed = closed;
  }

  function setSheetOpen(open) {
    if (!open) $("#results").scrollTop = 0;
    sheet.classList.toggle("is-closed", !open);
    syncPage();
    refit();
  }

  // The handle is a button: a tap or a key changes the position of the sheet.
  // A drag does the same, and no task needs it.
  let drag = null; // { y: where the pointer went down, travel: the px between the two positions, moved }
  let dragDone = false; // a drag changed the position, so the click that ends it is not a tap

  handle.addEventListener("pointerdown", (event) => {
    handle.setPointerCapture(event.pointerId);
    drag = { y: event.clientY, travel: sheet.offsetHeight - sheetPeek(), moved: 0 };
    dragDone = false;
  });

  handle.addEventListener("pointermove", (event) => {
    if (!drag) return;
    drag.moved = event.clientY - drag.y;
    if (Math.abs(drag.moved) < 6 && !sheet.classList.contains("is-dragging")) return;
    const offset = sheet.classList.contains("is-closed")
      ? Math.max(-drag.travel, Math.min(0, drag.moved))
      : Math.min(drag.travel, Math.max(0, drag.moved));
    sheet.classList.add("is-dragging");
    sheet.style.setProperty("--sheet-drag", `${offset}px`);
  });

  const endDrag = () => {
    if (!drag) return;
    const { moved } = drag;
    drag = null;
    sheet.classList.remove("is-dragging");
    sheet.style.removeProperty("--sheet-drag");
    // A shorter move is a tap with an unsteady finger: the click handles it.
    if (Math.abs(moved) > 24) {
      dragDone = true;
      setSheetOpen(moved < 0);
    }
  };
  handle.addEventListener("pointerup", endDrag);
  handle.addEventListener("pointercancel", endDrag);

  handle.addEventListener("click", () => {
    if (dragDone) {
      dragDone = false;
      return;
    }
    setSheetOpen(sheet.classList.contains("is-closed"));
  });

  // ---------------------------------------------------------------- card, switches, and map view of a phone

  /**
   * Show the short form or the open form of the card. A wide screen has only
   * the open form: there this function does nothing that shows.
   * focus: "from" or "to", the field that gets the focus when the card opens.
   */
  function setFolded(folded, focus) {
    const form = $("#trip-form");
    const changed = folded !== view.folded;
    const active = document.activeElement;
    const before = form.offsetHeight;
    view.folded = folded;
    panel.classList.toggle("is-folded", folded);
    foldButton.setAttribute("aria-expanded", String(!folded));
    if (!phone.matches) return;

    if (changed && !reducedMotion.matches && form.animate) {
      // The clip keeps the lower rows in the card while its height changes.
      // -4px: the focus ring of a field is outside the form.
      const clipPath = "inset(-4px -4px 0 -4px)";
      form.animate([{ height: `${before}px`, clipPath }, { height: `${form.offsetHeight}px`, clipPath }], MOTION);
    }
    // The form hides, so the focus goes to the card, as after a clear. On a
    // touch screen the keyboard goes away with it.
    if (folded && form.contains(active)) panel.focus();
    if (!folded && focus) $(`#${focus}`).focus();
  }

  for (const which of ["from", "to"]) {
    $(`#row-${which}`).addEventListener("click", () => setFolded(false, which));
  }
  foldButton.addEventListener("click", () => setFolded(!view.folded));

  const svg = (paths) => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
  const ICON_LAYERS = svg('<path d="M12 4 3 9l9 5 9-5-9-5Z"/><path d="m3 14 9 5 9-5"/>');
  const ICON_EXPAND = svg('<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>');
  const ICON_REDUCE = svg('<path d="M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5"/>');

  /** Add a button to the column of the map buttons. style.css shows it in the phone layout only. */
  function mapButton(label, attrs, icon) {
    const button = el("button", { type: "button", title: label, "aria-label": label, ...attrs });
    button.innerHTML = icon;
    const group = el("div", { class: "maplibregl-ctrl maplibregl-ctrl-group phone-only" }, button);
    if (map) {
      map.addControl({ onAdd: () => group, onRemove: () => group.remove() }, "top-right");
    } else {
      // Without a map the page has no column of map buttons.
      const column = $("#map .maplibregl-ctrl-top-right") || $("#map").appendChild(el("div", { class: "maplibregl-ctrl-top-right" }));
      column.append(group);
    }
    return button;
  }

  // On a phone the switches are a panel that this button opens.
  const layersButton = mapButton("Beltline rail and infill stations", { "aria-expanded": "false", "aria-controls": "layers" }, ICON_LAYERS);

  function setLayersOpen(open) {
    layersPanel.classList.toggle("is-open", open);
    layersButton.setAttribute("aria-expanded", String(open));
  }

  layersButton.addEventListener("click", () => {
    const open = !layersPanel.classList.contains("is-open");
    setLayersOpen(open);
    // The panel is before the map in the page: the Tab key does not go from the button to it.
    if (open) $("#show-beltline").focus();
  });

  for (const node of [layersPanel, layersButton]) {
    node.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !layersPanel.classList.contains("is-open")) return;
      setLayersOpen(false);
      layersButton.focus();
    });
  }

  // A press outside the open card or outside the panel of the switches puts it
  // away: the person went on to a different part of the page.
  document.addEventListener("pointerdown", (event) => {
    putAway = false;
    if (!phone.matches) return;
    if (!view.folded && !panel.contains(event.target)) {
      setFolded(true);
      putAway = true;
    }
    if (layersPanel.classList.contains("is-open") && !layersPanel.contains(event.target) && !layersButton.contains(event.target)) {
      setLayersOpen(false);
      putAway = true;
    }
  }, true);

  // The view that shows only the map. Without a map it has nothing to show.
  const mapOnlyButton = map ? mapButton("Show only the map", { "aria-pressed": "false" }, ICON_EXPAND) : null;

  function setMapOnly(on) {
    if (on === view.mapOnly) return;
    if (on) {
      setFolded(true);
      setLayersOpen(false);
    }
    view.mapOnly = on;
    document.body.classList.toggle("is-map-only", on);
    mapOnlyButton.setAttribute("aria-pressed", String(on));
    mapOnlyButton.innerHTML = on ? ICON_REDUCE : ICON_EXPAND;
    // The card and the sheet are out of view: the focus must not go there.
    panel.inert = on;
    sheet.inert = on;
    if (!on && document.activeElement === exitButton) mapOnlyButton.focus();
    exitButton.hidden = !on;
    // The button shows after the sheet left its place.
    if (on && !reducedMotion.matches && exitButton.animate) {
      exitButton.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 150, delay: 150, fill: "backwards", easing: "ease-out" });
    }
    syncPage();
    refit();
  }

  mapOnlyButton?.addEventListener("click", () => setMapOnly(!view.mapOnly));
  exitButton.addEventListener("click", () => setMapOnly(false));

  // ---------------------------------------------------------------- clear

  function clearTrip() {
    state.epoch += 1;
    state.planCounter += 1; // the answer to a request in progress must not fill the list again
    clearTimeout(whenTimer);
    popup?.remove();
    for (const which of ["from", "to"]) {
      state[which] = null;
      $(`#${which}`).value = "";
      state.markers[which]?.remove();
      search[which].reset();
    }
    setWhen("now");
    $("#when-time").value = "";
    state.itineraries = [];
    renderItineraries();
    select(-1);
    $("#retry").hidden = true;
    sheet.classList.remove("is-closed"); // the recent trips show again
    setStatus("");
    writeHash();
    if (map) mapReady.then(() => fitNetwork(true));
    // The button hides itself, so the focus needs a new place. A field would
    // open the keyboard of a touch screen: there the focus goes to the card.
    // On a phone the card also goes back to its short form, which has no field.
    setFolded(true);
    (window.matchMedia("(pointer: fine)").matches && !phone.matches ? $("#from") : panel).focus();
  }

  $("#clear").addEventListener("click", clearTrip);

  // A new size of the window is not a change of the sheet: it gets no animation.
  const resync = () => {
    lastVisible = 0;
    syncPage();
  };
  window.addEventListener("resize", resync);
  phone.addEventListener("change", () => {
    if (!phone.matches) {
      setMapOnly(false);
      setLayersOpen(false);
    }
    resync();
  });

  search.from = attachSearch("from");
  search.to = attachSearch("to");
  state.recent = readRecent();
  renderRecent();
  readHash();
  syncPage();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js").catch((error) => console.warn("service worker:", error));
  }
})();
