# Assumptions in the Beltline rail feed

Beltline rail does not exist. This feed describes a service that people
cannot ride. This file lists each value in the feed that is not from a
published source, with the reason for the value.

## Sources

Atlanta Beltline, Inc. (ABI) published these documents for the Beltline
Transit Study. The feed uses them in this order when they disagree.

| Short name | Document | Date |
|---|---|---|
| Boards | Open house boards, `InfoBoards_th_260831-2.pdf`, on `beltline.konveio.com/beltline-transit-study` | 2026-08-31 |
| Presentation | Citywide Conversation: Beltline Transit Study, on the study page at beltline.org | 2026-09-03 |
| Draft presentation | Citywide Conversation: Beltline Transit Study | 2025-08-12 |

ABI did not publish the final report before 2026-11-19. An ABI post of
2026-11-10 says the report "will be published in December".

**Check this feed against the final report when ABI publishes it.** Compare
the stop names, the stop positions, and the route paths. The public comments
can change the recommendations.

## What comes from ABI

- Three routes, each in two directions: the Beltline Loop, the Northern Loop,
  and the Southern Loop (Boards, Presentation).
- Service from 6:00 a.m. to 12:30 a.m., with a train on each route every
  20 minutes (Presentation).
- The names of 21 stations: the eight northwest stations and the 13
  southwest and southeast stations (Presentation).
- Four infill stations on MARTA rail: Armour Yard, Krog Street/Hulsey, Murphy
  Crossing, and Joseph E. Boone (Boards, Presentation).
- The position of each stop and the path of each track line. Both come from
  the street-level map on the board "How far can I go from Ponce City Market
  in 30 minutes?". `scripts/trace_abi_map.py` did the trace.
- One run time: 20 minutes 15 seconds eastbound and 20 minutes 45 seconds
  westbound for the northwest segment (Draft presentation, page 33).

## Invented values

### Stop names

ABI's maps show 31 stops as dots without a name. In `feed/src/stops.csv`,
these stops have kind `M` or `S`.

- Kind `M` (19 stops): the name is the nearest street in OpenStreetMap. The
  reason is that a rider can find the stop from its name.
- Kind `S` (12 stops): the dot is at an Atlanta Streetcar stop that exists
  today. The name is the name of that stop.
- "Centennial Olympic Park South" is a large dot on ABI's map, approximately
  140 m from the streetcar stop "Centennial Olympic Park". The feed keeps
  both stops because ABI's map shows both.
- "SEC District" is at the MARTA station that had the name "GWCC/CNN Center".
  The MARTA feed uses the new name.

### Stop positions

The transform from map pixels to coordinates uses 26 reference points: 15
MARTA rail stations and 11 streetcar stops. The RMS error at the reference
points is 30 m, and the largest error is 68 m. The error is approximately
10 m in Downtown, where the reference points are dense.

Pryor Road is at the south edge of ABI's map, which cuts the dot in half.
Its position has a larger error than the other stops.

### Route paths

- **Irwin Street to Krog Street/Hulsey.** The route map on the boards shows
  all trains on Randolph Street and Edgewood Avenue. The street-level map
  also shows a track line straight along the Beltline. The feed follows the
  route map.
- **Krog Street/Hulsey to Wylie Street.** The route map shows all trains
  through the Inman Park/Reynoldstown MARTA station. The street-level map
  also shows a track line on Wylie Street. The feed follows the route map.
  The Presentation lists the alignment at Hulsey Yard as unsettled.
- **Downtown.** The Atlanta Streetcar loop is one-way. The feed sends
  eastbound trains by Luckie Street and Edgewood Avenue, and westbound
  trains by Auburn Avenue and Peachtree Street, as the streetcar runs today.
- **Crosstown West.** It leaves the Beltline at Westview Drive. The Northern
  Loop thus does not stop at Langhorn/Enota. The Presentation lists
  Crosstown West as unsettled.
- **South edge of the map.** ABI's map cuts off a short part of the line at
  Pryor Road. The feed joins the two ends with a straight line.

### Run times

ABI gives one run time. The feed makes all other run times from two speeds.

- **Off the street: 14.8 mph.** This speed makes the traced northwest
  segment (5.06 miles) take 20 minutes 30 seconds, the mean of ABI's two
  values. The traced segment is shorter than ABI's 5.5 miles, because a
  trace cuts curves. The feed matches ABI's time, not ABI's speed of
  16.6 mph.
- **On the street: 9 mph.** ABI's table for the northwest alternatives
  gives 16.6 mph at 28% on the street, 13.7 mph at 45%, and 12.4 mph at 66%.
  A straight line through those points gives approximately 9 mph at 100%.
  `street_segments` in `feed/src/service.json` lists the segments that use
  this speed: Crosstown West, Downtown, Crosstown East, and Krog
  Street/Hulsey to Wylie Street.
- Each run time between two stops is a multiple of 15 seconds and includes
  the stop time.

The results are a lap of 87 minutes for the Beltline Loop, 77 to 78 minutes
for the Northern Loop, and 68 minutes for the Southern Loop.

### Timetable

- **One timetable for all days.** ABI gives one set of hours. The feed uses
  it on each day of the week.
- **Service dates: 2026-01-01 to 2028-12-31.** The dates have no meaning for
  a service that does not exist. The range is wide so that the feed stays
  usable when the MARTA feed changes.
- **Start and end of the day.** No train moves before 6:00 a.m. or after
  12:30 a.m. At 6:00 a.m., trains start at points all around each loop. At
  12:30 a.m., each train stops where it is. The reason is that each stop
  then has service for the full day.
- **Terminals.** The Beltline Loop and the Northern Loop start each lap at
  Armour Yard. The Southern Loop starts each lap at Murphy Crossing. A loop
  has no real terminal, but a timetable needs a point where a train waits
  for its next departure slot.
- **Wait at the terminal.** A lap is not a multiple of 20 minutes, so each
  train waits at its terminal: 13 minutes on the Beltline Loop, 2 to 3
  minutes on the Northern Loop, and 12 minutes on the Southern Loop. The
  two trips have the same `block_id`, so a rider stays on the train.
- **Spacing between routes.** ABI says that two routes give a train every
  10 minutes at a platform. A fixed headway of 20 minutes on each route
  cannot give an even 10 minutes on each shared section. The build script
  sets the minute at which each route leaves its terminal so that the
  smallest gap between two routes is as large as possible. The smallest
  gaps are 3.8 to 5.8 minutes, so the longest wait at a shared platform is
  approximately 16 minutes.

### Transfers to MARTA rail

- **Infill stations.** MARTA trains do not stop at the four infill stations
  today. `scripts/patch_marta.py` adds those stops to a copy of the MARTA
  feed when the OTP graph builds. The time at an infill stop is in
  proportion to its distance between the two stations around it. The patch
  does not delay the later stops of the train. The copy also keeps each rail
  trip without these stops, for a user who switches off the infill stations.
- **Krog Street/Hulsey.** ABI's map puts the infill station approximately
  130 m south of the Beltline stop on Edgewood Avenue. A rider walks between
  the two.
- **Other transfers.** OTP makes a walk transfer between a Beltline stop and
  a MARTA stop that is near it, from the OpenStreetMap street network. The
  feed has no `transfers.txt`.

## What the feed does not model

- Fares.
- Changes to MARTA bus routes around the line.
- Live arrivals.
- The MARTA Streetcar East extension as a separate service.
