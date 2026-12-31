# Assumptions in the Beltline rail feed

Beltline rail does not exist. This feed describes a service that people
cannot ride. This file lists each value in the feed that is not from a
published source, with the reason for the value.

## Sources

Atlanta Beltline, Inc. (ABI) published these documents for the Beltline
Transit Study.

| Short name | Document | Date |
|---|---|---|
| Final report | [Project Summary Memo](https://a-us.storyblok.com/f/1020195/x/eb53cac940/beltline-transit-study-project-summary-memo-december-2026.pdf) | Published 2026-12-30, dated 2026-03-13 |
| Appendix | [Technical Appendix](https://a-us.storyblok.com/f/1020195/x/78868e9a35/beltline-transit-study-technical-appendix-december-2026.pdf), 792 pages | Published 2026-12-30 |
| Operating plan | Appendix A-5.5, PDF pages 756 to 790 | 2026-04-01 |
| Boards | Open house boards, `InfoBoards_th_260831-2.pdf`, on `beltline.konveio.com/beltline-transit-study` | 2026-08-31 |
| Presentation | Citywide Conversation: Beltline Transit Study, on the study page at beltline.org | 2026-09-03 |

The Final report and the Appendix are the last documents of the study. Most
of their parts are older than the Presentation. The section "Where the
documents disagree" gives the choice for each conflict.

## What comes from ABI

- Three routes, each in two directions: the Beltline Loop, the Northern Loop,
  and the Southern Loop (Operating plan, Boards, Presentation).
- A train on each route every 20 minutes, on each day of the week (Operating
  plan, Table 1).
- Service from 6:00 a.m. to 12:30 a.m. (Appendix A-5.4, Table 3, and
  Presentation).
- An even gap of 10 minutes between the trains of two routes on the same track
  (Appendix A-5.4, Table 3). The feed has 9.5 to 10 minutes on each shared
  section.
- The run time and the signal delay between each pair of stops, for each
  route and direction, and 30 seconds at each stop (Operating plan, Tables 14
  to 19). They are in `feed/src/run_times.csv`.
- The time from one lap of a train to its next lap: 100 minutes on the
  Beltline Loop and the Northern Loop, and 80 minutes on the Southern Loop
  (Operating plan, section 2.3.1). The feed thus uses 28 trains, as ABI does.
- The names of the stops (Final report, Operating plan). The feed writes the
  short forms in full: "ASMB at Chestnut" is "Atlanta Student Movement
  Boulevard at Chestnut Street".
- Four infill stations on MARTA rail: Armour Yard, Krog Street/Hulsey, Murphy
  Crossing, and Joseph E. Boone (Final report, Operating plan).
- The position of each stop and the path of each track line. Both come from
  the street-level map on the board "How far can I go from Ponce City Market
  in 30 minutes?". `scripts/trace_abi_map.py` did the trace. Figure 7 of the
  Operating plan shows the same positions: 51 of the 52 points are within 5 m.
  The other one, Pryor Road, was 23 m too far north. Its position and the
  track near it come from Figure 7, and so does the position of the Krog
  Street/Hulsey infill station. One pixel of Figure 7 is approximately 7 m, so
  a smaller difference cannot be measured.

## Where the documents disagree

- **Hours.** The Operating plan has 20 hours of service each day and gives no
  start time. Appendix A-5.4 and the Presentation give 6:00 a.m. to 12:30 a.m.,
  which is 18.5 hours. The feed uses the only clock times that ABI gives.
- **Lap times.** Appendix A-5.3 (2026-02-20) has a second set of lap times
  from a simulation: 81 minutes for the Beltline Loop, 82 to 85 minutes for
  the Northern Loop, and 70 minutes for the Southern Loop. The feed uses the
  Operating plan, which is newer and gives each pair of stops.
- **Inman Park/Reynoldstown to Wylie Street.** The Operating plan gives 159 to
  161 seconds on the Southern Loop and 105 seconds on the Beltline Loop, on
  the same track. The feed keeps both.
- **Beltline Loop, clockwise (Table 18).** One row has the name "Edgewood @
  Boulevard" where its distance and the other direction show "Edgewood @
  Beltline". The next row has a signal delay of 30 seconds, but its total
  needs 60 seconds. The feed uses the corrected values. The lap in the feed is
  30 seconds shorter than ABI's total, which counts the stop at Wylie Street
  two times.
- **Distances.** ABI's distances are longer than the traced lines on some
  sections, mostly between 10th Street and Ponce City Market (0.99 miles and
  0.68 miles). The maps agree with the feed, so the feed keeps its lines. The
  run times are ABI's and do not use the length of the lines.
- **Martin Luther King Jr. Drive.** Figure 7 calls this stop "Lena Street".
  The feed uses the name in the Final report.

## Invented values

### Stop positions

The transform from map pixels to coordinates uses 26 reference points: 15
MARTA rail stations and 11 streetcar stops. The RMS error at the reference
points is 30 m, and the largest error is 68 m. The error is approximately
10 m in Downtown, where the reference points are dense.

### Route paths

- **Krog Street Market to Edgewood Avenue.** All trains use Randolph Street and
  Edgewood Avenue, as on the route map on the boards. The distances in the
  Operating plan agree with this path. The street-level map also shows a track
  line straight along the Beltline.
- **Edgewood Avenue to Wylie Street.** All trains go through the Inman
  Park/Reynoldstown MARTA station, as in the Operating plan. The street-level
  map also shows a track line on Wylie Street. The Presentation lists the
  alignment at Hulsey Yard as unsettled, and the Final report does not settle
  it.
- **Downtown.** The Atlanta Streetcar loop is one-way. The feed sends
  eastbound trains by Luckie Street and Edgewood Avenue, and westbound
  trains by Auburn Avenue and Peachtree Street, as the streetcar runs today.
- **Centennial Olympic Park.** Trains pass this streetcar stop and do not
  stop. The text of the Operating plan lists the stop, but its run-time tables
  go directly between Carnegie Way or Luckie Street and the stop on Centennial
  Olympic Park Drive at Walton Street, approximately 140 m away.
- **Crosstown West.** It leaves the Beltline at Westview Drive. The Northern
  Loop thus does not stop at Enota Park/Langhorn Street. The Presentation lists
  Crosstown West as unsettled.

### Timetable

- **Service dates: 2026-01-01 to 2028-12-31.** The dates have no meaning for
  a service that does not exist. The range is wide so that the feed stays
  usable when the MARTA feed changes.
- **Start and end of the day.** No train moves before 6:00 a.m. or after
  12:30 a.m. At 6:00 a.m., trains start at points all around each loop. At
  12:30 a.m., each train stops where it is. The reason is that each stop
  then has service for the full day.
- **Terminals.** ABI gives the length of the wait between two laps, but not
  the place. The feed puts each wait where the train leaves the track of one
  route and joins the track of another. Only there does a wait keep the even
  gap of 10 minutes on both tracks. The second route goes through without a
  wait. The stops are:
  - Enota Park/Langhorn Street: Beltline Loop and Southern Loop, clockwise.
  - Martin Luther King Jr. Drive: Beltline Loop and Northern Loop,
    counterclockwise.
  - Westview Drive at Lawton Street: Northern Loop clockwise and Southern Loop
    counterclockwise.
- **Wait at the terminal.** Each train waits 21 minutes on the Beltline Loop,
  25 to 26 minutes on the Northern Loop, and 14 minutes on the Southern Loop.
  The two trips have the same `block_id`, so a rider stays on the train.
- **Departure minutes.** ABI gives no departure times. The build script sets
  the second at which each route leaves its terminal so that the smallest gap
  between two routes is as large as possible.

### Transfers to MARTA rail

- **Infill stations.** MARTA trains do not stop at the four infill stations
  today. `scripts/patch_marta.py` adds those stops to a copy of the MARTA
  feed when the OTP graph builds. The time at an infill stop is in
  proportion to its distance between the two stations around it. The patch
  does not delay the later stops of the train. The copy also keeps each rail
  trip without these stops, for a user who switches off the infill stations.
- **Krog Street/Hulsey.** Figure 7 puts the infill station approximately
  180 m southeast of the Beltline stop on Edgewood Avenue. A rider walks
  between the two.
- **Other transfers.** OTP makes a walk transfer between a Beltline stop and
  a MARTA stop that is near it, from the OpenStreetMap street network. The
  feed has no `transfers.txt`.
- **Murphy Crossing.** The Beltline stop and the infill station have the same
  coordinates, so the transfer has no walk. ABI did not select the site of the
  infill station yet. The real transfer will take longer.

## What the feed does not model

- Fares.
- Changes to MARTA bus routes around the line.
- Live arrivals.
- The MARTA Streetcar East extension as a separate service.
