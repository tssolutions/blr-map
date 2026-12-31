# Beltline Rail Map

A map app that gives transit directions around Atlanta as if Beltline rail
existed.

**Beltline rail is a proposal. It is not in service.** The routes and the
stops come from the Beltline Transit Study by Atlanta Beltline, Inc. The
run times and the headway come from its final report. The departure times are
invented. [`feed/ASSUMPTIONS.md`](feed/ASSUMPTIONS.md) lists each invented
value.

This project has no connection to Atlanta Beltline, Inc. or to MARTA.

## How it works

1. `feed/` is a GTFS feed for Beltline rail: three routes, 51 stops, and a
   train on each route every 20 minutes from 6:00 a.m. to 12:30 a.m.
2. OpenTripPlanner (OTP) builds one graph from that feed, the MARTA GTFS
   feed, and the OpenStreetMap streets of metro Atlanta.
3. `app/` is a progressive web app. It shows a map, searches for places and
   addresses, and asks for trip options.
4. `scripts/plan_filter.py` is between the app and OTP. The app sends a
   start, an end, a time, and the state of two switches. The filter checks
   these values and sends OTP one fixed query. No other request gets to OTP.
5. `scripts/address_search.py` finds addresses, streets, and places for the
   app. It reads one SQLite file and asks no other server.

## Requirements

- Linux on x86-64, with `bash`, `curl`, and Python 3. The scripts ran with
  Python 3.14.
- [`uv`](https://docs.astral.sh/uv/), which runs the Python scripts
  that need a package.
- Approximately 1.4 GB of disk space.
- Memory: the graph build runs with a heap limit of 8 GB and the server with
  4 GB. The real need is not measured.

The scripts install nothing on the system. They put the JDK and OTP in
`.tools/`, the downloads in `data/`, and the graph in `build/`. Git ignores
these three directories.

## Run the app

1. Download the JDK and OTP (approximately 330 MB).

   ```bash
   scripts/fetch_tools.sh
   ```

2. Download the MARTA feed and the OpenStreetMap data (approximately
   380 MB).

   ```bash
   scripts/fetch_data.sh
   ```

3. Build the graph. This step also builds and checks the Beltline feed.

   ```bash
   scripts/build_graph.sh
   ```

4. Download the address data (approximately 90 MB) and build the address
   file. The build takes approximately 15 seconds.

   ```bash
   uv run --no-project --with duckdb==1.4.3 scripts/fetch_addresses.py
   ```

   ```bash
   uv run --no-project --with pyshp==3.0.3 scripts/build_addresses.py
   ```

5. Start OTP. Keep it open.

   ```bash
   scripts/run_otp.sh
   ```

6. In a second terminal, start the app.

   ```bash
   python3 scripts/dev_server.py
   ```

7. Open `http://localhost:8000` in a browser.

To see a trip that uses Beltline rail, set the start to "Ponce City Market"
and the end to "Pittsburgh Yards", and select a time in the day.

Two switches set what the map and the trips include. On a wide screen they
are above the trip options. On a phone, the layers button on the map opens
them.

- **Infill stations**: the four proposed stations on MARTA rail.
- **Beltline rail**: the three proposed routes.

On a phone, the trip form is one row with the start and the end. Tap the
start or the end to open the form. The form folds again when the app looks
for trips, and when you touch the map. The last map button shows only the
map.

The address bar keeps a switch that is off, so a shared link shows the same
trips.

**Clear** empties the start, the end, the time, and the trip options. It does
not change the two switches.

**Recent trips** lists the last 10 trips that the app found options for. It
shows while the start and the end are empty. Select a trip to plan it again
with the time and the switches that the page shows. The list is in the storage
of the browser, and the app does not send it to a server.

## Deploy to a container

`deploy/deploy.sh` copies the app, the plan filter, the address search, OTP,
the JDK, the built graph, and the address file to a Debian container, and
starts four services there:

- `blr-otp`: OTP on the loopback address, port 8080.
- `blr-plan`: the plan filter on the loopback address, port 8081. It runs
  with the `python3` package of Debian.
- `blr-search`: the address search on the loopback address, port 8082. It
  uses approximately 70 MB of memory.
- `caddy`: the app on port 8000. It passes trip-plan requests to the plan
  filter, and searches to the address search. It passes no request to OTP.

The container does not build the graph or the address file. Build them on
this machine first (steps 1 to 4 above).

1. Make sure that `ssh <host>` logs in to the container and that `sudo`
   needs no password there.
2. Run the script. The default host is `blr-map`.

   ```bash
   deploy/deploy.sh
   ```

3. Put a reverse proxy with TLS in front of port 8000. The app needs HTTPS
   to install as an app on a phone.

Run the script again after each change to the app, the feed, or the graph.

## Change the Beltline feed

The files in `feed/src/` are the source of the feed.

| File | Contents |
|---|---|
| `stops.csv` | The stop names and positions. |
| `segments.geojson` | The track line between each pair of adjacent stops. |
| `run_times.csv` | The run time and the signal delay between stops, for each route and direction. |
| `service.json` | The routes, the hours, the headway, the stop time, and the cycle times. |
| `infill.csv` | The proposed infill stations on MARTA rail. |

1. Edit a file in `feed/src/`.
2. Run `python3 scripts/build_feed.py`.
3. Run `python3 scripts/check_feed.py`.
4. Run `scripts/build_graph.sh`, then start OTP again.

`scripts/trace_abi_map.py` made `stops.csv` and `segments.geojson` from a
map in the study. Run it again only to start over from that map. It writes
over both files, and you lose the correction at Pryor Road.

## Update the MARTA timetable

A MARTA file is valid for a few months. `scripts/patch_marta.py` moves its
end date to the end date in `feed/src/service.json`, so the app continues to
use the last timetable that you downloaded. After the original end date, the
MARTA times can be different from the real times, and holidays have normal
service.

To get the current timetable:

1. Delete `data/marta/`.
2. Run `scripts/fetch_data.sh`.
3. Run `scripts/build_graph.sh`, then start OTP again.

## Update the place list

`app/data/places.json` holds the MARTA stations and approximately 7,600
places from OpenStreetMap. The app searches this list in the browser. The
list accepts spelling errors. `scripts/build_places.py` selects the kinds of
place.

1. Run `scripts/fetch_data.sh`.
2. Run the script.

   ```bash
   uv run --no-project --with osmium==4.3.2 scripts/build_places.py
   ```

## Update the address search

| Data | Source | Precision |
|---|---|---|
| Addresses in Fulton County and DeKalb County | The address points of the two counties | The building |
| Addresses in 11 more counties | The US Census Bureau: the first and the last house number of each block | Approximate, on the correct block |
| Restaurants, shops, and other places | Overture Maps | The building |

1. Delete the files in `data/addresses/` that you want to replace.
2. Do step 4 of "Run the app" again.
3. Run `python3 scripts/test_address_search.py`.

Do not add the address points of Gwinnett County: its license does not
permit you to share them. The terms of Clayton County and Cobb County are not
clear.

## Change the trip query

The plan filter sends OTP one query only: `PLAN_QUERY` in
`scripts/plan_filter.py`. The filter refuses each request that is not a
start, an end, a time, and the two switches.

The graph holds each MARTA rail trip two times: with the infill stations and
without them. The filter tells OTP to leave out one of the two sets. If MARTA
changes the ids of its rail routes, `scripts/patch_marta.py` stops the graph
build. Then correct `RAIL_WITH_INFILL` in `scripts/plan_filter.py`.

1. Edit `PLAN_QUERY` in `scripts/plan_filter.py`.
2. Edit the code in `app/app.js` that reads the answer.
3. Run `python3 scripts/test_plan_filter.py`.
4. Start the app again.

## Layout

| Path | Contents |
|---|---|
| `feed/` | The Beltline rail GTFS files, their source, and the assumptions. |
| `scripts/` | The scripts that download the data, build the feed, and build the graph. Also the plan filter and the development server. |
| `otp/` | The OTP configuration files. |
| `app/` | The progressive web app. `app/config.js` names each outside service. |
| `deploy/` | The files that put the app on a container: a Caddyfile, two systemd units, and two scripts. |

## Outside services

The app sends requests to one service that is not part of this project:
OpenFreeMap, for the map tiles. `app/config.js` sets it. The
Content-Security-Policy in `deploy/Caddyfile` permits this host only. If you
change the service, change the policy too. Each request gives the IP address
of the user to the service. The app shows no notice about these requests.

The text that a user types and the points that a user clicks go to the
address search on your own host. The search writes them to no log.

This service is a default for development. It is not a decision for a public
app.

## Limits

- The MARTA times are correct only until the original end date of the MARTA
  file. See "Update the MARTA timetable".
- Trips after 2028-12-31 have no timetable. The end date is in
  `feed/src/service.json`.
- The app has no live arrivals.
- The app needs WebGL for the map. Without WebGL, it shows the trip list
  only.
- `scripts/dev_server.py` is for development only. Use `deploy/` for a
  host.
- The address search does not find the corner of two streets.
- The address search has no limit for each user. Put a rate limit in front of
  a public host.
- The plan filter lets OTP work on 4 requests at one time and refuses the
  rest with status 503. It has no limit for each address. Put a rate limit
  in front of a public host.
- Nobody read the terms of use for the MARTA data feeds for this project.
  Read them before the app becomes public.

## Data credits

- Routes and stops: Beltline Transit Study, Atlanta Beltline, Inc.
- Transit schedules: Metropolitan Atlanta Rapid Transit Authority.
- Streets, places, and map: OpenStreetMap contributors.
- Addresses: Fulton County, Georgia (as is, with no guarantee); DeKalb County,
  Georgia (CC BY 4.0); US Census Bureau TIGER/Line.
- Restaurants, shops, and other places: Overture Maps Foundation
  (CDLA-Permissive-2.0, Apache-2.0, and CC0-1.0).
- Map library: MapLibre GL JS (BSD 3-Clause; see `app/vendor/`).
