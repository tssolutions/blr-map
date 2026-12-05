// Settings for the app. Change the services here. The Content-Security-Policy
// in deploy/Caddyfile also names the hosts of the map tiles and the address
// search: change them there too.
window.BLR_CONFIG = {
  // The trip-plan path. It has the same origin as the app. The web server
  // passes it to scripts/plan_filter.py, and the filter asks OTP.
  planUrl: "/otp/plan",
  // Vector map style. OpenFreeMap needs no key.
  mapStyle: "https://tiles.openfreemap.org/styles/positron",
  mapFont: "Noto Sans Regular",
  // Address search (Photon API). The app sends the typed text to this host.
  geocoderUrl: "https://photon.komoot.io",
  // The feed id of the Beltline rail feed in OTP.
  beltlineFeedId: "BLR",
  timeZone: "America/New_York",
  center: [-84.392, 33.765],
  zoom: 11.4,
  // West, south, east, north: the area that the OTP graph covers.
  bbox: [-84.75, 33.45, -84.05, 34.12],
};
