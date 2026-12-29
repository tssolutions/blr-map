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
  };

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

  function setStatus(text, isError = false) {
    const status = $("#status");
    status.textContent = text;
    status.classList.toggle("error", isError);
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
      created.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
      created.addControl(new maplibregl.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "bottom-right");
      return created;
    } catch (error) {
      console.warn("no map:", error.message);
      const box = $("#map");
      box.classList.add("no-map");
      box.replaceChildren(el("p", {}, "This browser cannot draw the map, because WebGL is off. Directions still work."));
      $("#hint").textContent = "";
      return null;
    }
  }
  const map = createMap();

  /** Padding that keeps a fitted view clear of the panel and of the layer card. */
  function viewPadding(margin) {
    const panel = $("#panel").getBoundingClientRect();
    const layers = $("#layers").getBoundingClientRect();
    // On a phone the map buttons and the attribution are at the top too.
    const buttons = document.querySelector(".maplibregl-ctrl-bottom-right")?.getBoundingClientRect().bottom || 0;
    return window.matchMedia("(max-width: 700px)").matches
      ? { top: Math.max(layers.bottom, buttons) + margin, right: margin, left: margin, bottom: panel.height + margin }
      : { top: margin, right: layers.width + margin + 12, bottom: margin, left: panel.width + margin + 12 };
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

    if (!state.from && !state.to) {
      const network = new maplibregl.LngLatBounds();
      state.stations.forEach((f) => network.extend(f.geometry.coordinates));
      map.fitBounds(network, { padding: viewPadding(30), animate: false });
    }

    map.on("mouseenter", STOP_LAYERS, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", STOP_LAYERS, () => { map.getCanvas().style.cursor = ""; });
  });

  function showLayers() {
    for (const [name, layers] of Object.entries(LAYERS)) {
      for (const layer of layers) map.setLayoutProperty(layer, "visibility", state.show[name] ? "visible" : "none");
    }
  }

  let popup = null;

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
          option.label, option.sub ? el("small", {}, option.sub) : null)));
      if (note) list.append(el("li", { class: "note", role: "presentation", onmousedown: (e) => e.preventDefault() }, note));
      list.hidden = !options.length && !note;
      input.setAttribute("aria-expanded", String(!list.hidden));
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

    input.addEventListener("focus", () => {
      if (!state[which] && (options.length || note)) render();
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
  }

  // ---------------------------------------------------------------- endpoints

  function setEndpoint(which, place, { replan = true } = {}) {
    state[which] = place;
    $(`#${which}`).value = place.label;
    if (map && !state.markers[which]) {
      const pin = el("div", { class: `map-pin ${which}` }, which === "from" ? "A" : "B");
      const marker = new maplibregl.Marker({ element: pin, draggable: true });
      marker.on("dragend", async () => {
        const { lat, lng } = marker.getLngLat();
        const label = (await reverseGeocode(lat, lng)) || `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
        setEndpoint(which, { label, lat, lon: lng });
      });
      state.markers[which] = marker;
    }
    state.markers[which]?.setLngLat([place.lon, place.lat]).addTo(map);
    if (replan && state.from && state.to) plan();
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
    if (!state.from || !state.to) {
      setStatus("Choose a start and an end from the list, or tap the map.", true);
      return;
    }
    const counter = ++state.planCounter;
    const when = $("#when-mode").value === "at" && $("#when-time").value
      ? fromLocalInput($("#when-time").value)
      : new Date();
    // The plan filter refuses a label of more than 200 characters. Array.from
    // makes the cut between characters, also for a character of two code units.
    const place = (p) => ({ label: Array.from(String(p.label)).slice(0, 200).join(""), lat: p.lat, lon: p.lon });

    $("#go").disabled = true;
    setStatus("Looking for trips…");
    try {
      const response = await fetch(cfg.planUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ from: place(state.from), to: place(state.to), time: toOffsetIso(when), ...state.show }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const result = await response.json();
      if (counter !== state.planCounter) return; // a newer request replaced this one
      if (result.errors?.length) throw new Error(result.errors[0].message);

      const { edges, routingErrors } = result.data.planConnection;
      state.itineraries = edges.map((edge) => normalize(edge.node));
      // The switches are on the map, away from this list: say here what is off.
      const off = [state.show.beltline ? null : "Beltline rail", state.show.infill ? null : "infill stations"].filter(Boolean);
      const without = off.length ? ` Without ${off.join(" or ")}.` : "";
      if (!state.itineraries.length) {
        const code = routingErrors[0]?.code;
        setStatus((ROUTING_MESSAGES[code] || "No trip found for these two places.") + without, true);
      } else {
        const count = state.itineraries.length;
        setStatus(`${count} trip ${count === 1 ? "option" : "options"}, leaving after ${clock(when)}.${without}`);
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
      setStatus(`The trip planner did not answer (${error.message}). Check that the OTP server runs.`, true);
    } finally {
      if (counter === state.planCounter) $("#go").disabled = false;
    }
  }

  function chip(leg) {
    if (!leg.transitLeg) return el("span", { class: "chip chip-walk" }, `Walk ${duration(leg.duration)}`);
    return el("span", {
      class: "chip",
      style: `background:#${leg.route.color || "55607a"};color:#${leg.route.textColor || "ffffff"}`,
    }, routeName(leg));
  }

  function renderItineraries() {
    $("#hint").hidden = state.itineraries.length > 0;
    $("#itineraries").replaceChildren(...state.itineraries.map((itinerary, i) => {
      const chips = [];
      itinerary.legs.forEach((leg, j) => {
        if (j) chips.push(el("span", { class: "chip-sep", "aria-hidden": "true" }, "›"));
        chips.push(chip(leg));
      });
      const transfers = itinerary.numberOfTransfers;
      const meta = [
        transfers === 0 ? "No transfer" : `${transfers} ${transfers === 1 ? "transfer" : "transfers"}`,
        `${distance(itinerary.walkDistance)} walk`,
      ].join(" · ");
      return el("li", {},
        el("button", { type: "button", class: "itin", "aria-pressed": "false", onclick: () => select(i) },
          el("div", { class: "itin-top" },
            el("span", { class: "itin-time" }, `${clock(itinerary.start)} – ${clock(itinerary.end)}`),
            el("span", { class: "itin-dur" }, duration(itinerary.duration))),
          el("div", { class: "chips" }, chips),
          el("div", { class: "itin-meta" }, meta, " ",
            itinerary.usesBeltline ? el("span", { class: "tag" }, "Uses Beltline Rail 😍") : null)));
    }));
  }

  function renderDetail(itinerary) {
    const steps = itinerary.legs.map((leg) => {
      const body = leg.transitLeg
        ? [
          el("p", {}, chip(leg), " ", isBeltline(leg) ? el("span", { class: "tag" }, "Proposed") : null),
          el("p", {}, `Board at ${tidy(leg.from.name)}`),
          el("p", { class: "sub" }, `${tidy(leg.headsign || "")} · ${duration(leg.duration)} · ${leg.route.agency?.name || ""}`),
          el("p", {}, `Get off at ${tidy(leg.to.name)} at ${clock(leg.endTime)}`),
        ]
        : [
          el("p", {}, `Walk to ${tidy(leg.to.name)}`),
          el("p", { class: "sub" }, `${duration(leg.duration)} · ${distance(leg.distance)}`),
        ];
      return el("li", { class: `step ${leg.transitLeg ? "step-transit" : "step-walk"}` },
        el("span", { class: "step-time" }, clock(leg.startTime)),
        el("div", {
          class: "step-body",
          style: leg.transitLeg ? `border-left-color:#${leg.route.color || "55607a"}` : "",
        }, body));
    });
    steps.push(el("li", { class: "step" },
      el("span", { class: "step-time" }, clock(itinerary.end)),
      el("div", { class: "step-body" }, el("p", {}, `Arrive at ${state.to?.label || "the end"}`))));
    $("#detail").replaceChildren(el("h2", {}, "Steps"), el("ol", { class: "steps" }, steps));
  }

  async function select(index) {
    state.selected = index;
    document.querySelectorAll(".itin").forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
    const itinerary = state.itineraries[index];
    $("#detail").hidden = !itinerary;
    if (itinerary) renderDetail(itinerary);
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
    map.fitBounds(bounds, { padding: viewPadding(50), maxZoom: 15, duration: 600 });
  }

  // ---------------------------------------------------------------- page state

  // The address bar holds the trip, so a reload or a shared link shows it again.
  function writeHash() {
    const part = (p) => `${p.lat.toFixed(5)},${p.lon.toFixed(5)},${encodeURIComponent(p.label)}`;
    const params = [`from=${part(state.from)}`, `to=${part(state.to)}`];
    if ($("#when-mode").value === "at" && $("#when-time").value) params.push(`time=${$("#when-time").value}`);
    for (const [name, on] of Object.entries(state.show)) if (!on) params.push(`${name}=0`);
    history.replaceState(null, "", `#${params.join("&")}`);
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
    if (/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(params.get("time") || "")) {
      $("#when-mode").value = "at";
      $("#when-time").value = params.get("time");
      $("#when-time").hidden = false;
    }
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

  $("#when-mode").addEventListener("change", (event) => {
    const input = $("#when-time");
    input.hidden = event.target.value !== "at";
    if (!input.hidden && !input.value) input.value = toLocalInput(new Date());
  });

  $("#trip-form").addEventListener("submit", (event) => {
    event.preventDefault();
    plan();
  });

  attachSearch("from");
  attachSearch("to");
  readHash();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js").catch((error) => console.warn("service worker:", error));
  }
})();
