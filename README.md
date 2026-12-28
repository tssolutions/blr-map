# Beltline Rail Map

A map app that gives transit directions around Atlanta as if Beltline rail
existed.

**Beltline rail is a proposal. It is not in service.** The routes and the
stops come from the Beltline Transit Study by Atlanta Beltline, Inc. The
timetable is invented. [`feed/ASSUMPTIONS.md`](feed/ASSUMPTIONS.md) lists
each invented value.

This project has no connection to Atlanta Beltline, Inc. or to MARTA.

## How it works

1. `feed/` is a GTFS feed for Beltline rail: three routes, 52 stops, and a
   train on each route every 20 minutes from 6:00 a.m. to 12:30 a.m.
2. OpenTripPlanner (OTP) builds one graph from that feed, the MARTA GTFS
   feed, and the OpenStreetMap streets of metro Atlanta.
3. `app/` is a progressive web app. It shows a map, searches for places and
   addresses, and asks for trip options.
4. `scripts/plan_filter.py` is between the app and OTP. The app sends a
   start, an end, and a time. The filter checks these values and sends OTP
   one fixed query. No other request gets to OTP.

## Requirements

- Linux on x86-64, with `bash`, `curl`, and Python 3. The scripts ran with
  Python 3.14.
- [`uv`](https://docs.astral.sh/uv/), which runs one Python script that
  needs a package.
- Approximately 1.1 GB of disk space.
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

4. Start OTP. Keep it open.

   ```bash
   scripts/run_otp.sh
   ```

5. In a second terminal, start the app.

   ```bash
   python3 scripts/dev_server.py
   ```

6. Open `http://localhost:8000` in a browser.

To see a trip that uses Beltline rail, set the start to "Ponce City Market"
and the end to "Pittsburgh Yards", and select a time in the day.

## Deploy to a container

`deploy/deploy.sh` copies the app, the plan filter, OTP, the JDK, and the
built graph to a Debian container, and starts three services there:

- `blr-otp`: OTP on the loopback address, port 8080.
- `blr-plan`: the plan filter on the loopback address, port 8081. It runs
  with the `python3` package of Debian.
- `caddy`: the app on port 8000. It passes trip-plan requests to the plan
  filter. It passes no request to OTP.

The container does not build the graph. Build it on this machine first
(steps 1 to 3 above).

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
| `service.json` | The routes, the hours, the headway, and the speed rules. |
| `infill.csv` | The proposed infill stations on MARTA rail. |

1. Edit a file in `feed/src/`.
2. Run `python3 scripts/build_feed.py`.
3. Run `python3 scripts/check_feed.py`.
4. Run `scripts/build_graph.sh`, then start OTP again.

`scripts/trace_abi_map.py` made `stops.csv` and `segments.geojson` from a
map in the study. Run it again only to start over from that map. It writes
over both files.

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

## Change the trip query

The plan filter sends OTP one query only: `PLAN_QUERY` in
`scripts/plan_filter.py`. The filter refuses each request that is not a
start, an end, and a time.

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

The app sends requests to two services that are not part of this project.
`app/config.js` sets both. The Content-Security-Policy in `deploy/Caddyfile`
permits these two hosts only. If you change a service, change the policy
too.

- **Map tiles:** OpenFreeMap.
- **Address search:** the public Photon server at `photon.komoot.io`. The app
  sends these data to this server:
  - the text that a user types in the start field or the end field, after a
    pause of 0.7 seconds;
  - the coordinates of each point that a user clicks on the map, unless the
    point is a Beltline rail stop;
  - the new coordinates of a pin, each time a user moves the pin.

Each request also gives the IP address of the user to the service. The app
shows no notice about these requests.

The public Photon server refuses a client that sends many requests in a short
time. The app then shows a message and continues with its own place list.

These two are defaults for development. They are not a decision for a
public app.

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
- The plan filter lets OTP work on 4 requests at one time and refuses the
  rest with status 503. It has no limit for each address. Put a rate limit
  in front of a public host.
- Nobody read the terms of use for the MARTA data feeds for this project.
  Read them before the app becomes public.

## Data credits

- Routes and stops: Beltline Transit Study, Atlanta Beltline, Inc.
- Transit schedules: Metropolitan Atlanta Rapid Transit Authority.
- Streets, places, and map: OpenStreetMap contributors.
- Map library: MapLibre GL JS (BSD 3-Clause; see `app/vendor/`).
