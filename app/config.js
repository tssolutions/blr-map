// Settings for the app. Change the services here. The Content-Security-Policy
// in deploy/Caddyfile also names the hosts of the map tiles and the address
// search: change them there too.
window.BLR_CONFIG = {
  // The OTP GraphQL API. The path has the same origin as the app, so the web
  // server must pass /otp/ to the OTP server.
  otpUrl: "/otp/gtfs/v1",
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
