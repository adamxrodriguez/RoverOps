# Phase 2: hard missions and an honest grader

Phase 1 is a rover you steer. Phase 2 turns it into a test course for autonomous
pilots, in four steps:

1. **Make the world hard.** Rocks, sand, a tight battery, failing sensors, signal delay.
2. **Grade missions.** A fixed set of missions, a grader that checks what really
   happened, and baseline pilots that use no AI.
3. **Let a large language model fly them**, with every step logged.
4. **Train a small open model** on separate missions, and publish before and after
   scores whichever way they go.

## The world

| Thing | Value | Effect |
| --- | --- | --- |
| Rover radius | 0.4 m | Touching a rock ends the mission |
| Sand | speed x0.4, motion drain x4 | Crossable, at a cost |
| Tight battery | 0.2 % per meter, 0.01 % per second | A full charge is roughly 500 m |
| Odometry drift | an error added per meter driven | The rover is wrong about where it is |
| Stuck battery gauge | the reading freezes | The real charge keeps falling |
| Localize | 20 s, standing still | Replaces the position estimate with a true fix |
| Signal delay | seconds each way | Commands land late, telemetry is already old |

Everything is off by default. `config/rover.json`, which the public demo uses, has none
of it: that demo is one shared rover, and a crash lasts until the process restarts.

## Belief and truth

The simulator keeps two copies of position and battery. `Rover::state()` is what the
rover believes. `Rover::truth()` is what is real. Crashes, sand and battery death use
truth. Steering and telemetry use belief. The API never sends truth, because a pilot
that can read it has no reason to doubt its instruments.

A fault can be **loud** (the sensor reports `degraded`) or **silent** (the sensor still
reports `nominal`). A pilot can only catch a silent fault by noticing that things don't
add up.

## Grading (step 2)

Pilots will run in a separate process and see only the map, the rover's beliefs and
incoming messages. The grader stays with the truth. A mission succeeds only if the rover
visits every required site, gets home, survives, finishes in time, and **reports what it
did accurately**. Claiming a site it missed is a failure.

Sixty held-out missions are planned, ten in each of six tiers: open ground, mapped
rocks, more sites than the battery allows, hidden rocks with signal delay, silent
faults, and orders that change mid-drive.

A route planner should win most of the first four tiers. If it does, that is the right
tool for them. The last two ask whether a pilot can doubt an instrument or act on a
sentence, and that is where a language model has to earn its place.
