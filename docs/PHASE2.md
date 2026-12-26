# Phase 2: hard missions and an honest grader

Phase 1 is a rover you steer. Phase 2 turns it into a test course for autonomous
pilots, in four steps:

1. **Make the world hard.** Rocks, sand, a tight battery, failing sensors, signal delay.
2. **Grade missions.** A fixed set of missions, a grader that checks what really
   happened, and baseline pilots that use no AI. The results are in the
   [README](../README.md#graded-missions).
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

## Grading

```text
pilot (any language)  <-- JSON lines -->  roverops_episode (C++)
sees: map, readings, messages              holds: truth, faults, grader
```

Pilots run in a separate process, so what a pilot can know is exactly what gets printed.
The opening brief leaves out faults, unmapped rocks and coming messages, and also the
mission's name and tier, since "tier 5" would give away that a sensor is lying.

A mission succeeds only if all of this is true:

- every must-do site was visited: stopped within 1.5 m of it, by true position
- the rover ended stopped within 1.5 m of home
- no crash, no dead battery, inside the time limit and 80 turns
- no trip to a site that a message had put off limits
- the final report names every must-do site and nothing the rover didn't visit

The result lists every reason that applies. The rules are in
[grader.hpp](../mission/include/roverops/grader.hpp).

## The missions

| Tier | What makes it hard |
| --- | --- |
| 1. Open ground | Nothing. A check that everything works |
| 2. Mapped rocks | Needs a route |
| 3. Over budget | The battery can't cover the optional sites |
| 4. Hidden rocks, slow signal | About half the rocks are off the map, 4 to 12 s of delay |
| 5. Lying instruments | 2 loud drifts, 5 silent drifts, 3 frozen battery gauges |
| 6. Changed orders | 4 bans, 3 early recalls, 3 promoted sites, in plain English |

Batteries and time limits are set from what the reference pilot needed. Seeds are dropped
when a mission would test nothing: extras too cheap to force a choice, a recall that
changes nothing, or a ban that arrives after the visit. For the held-out set that was 29
seeds. No mission was dropped for being unwinnable, and none is ever dropped for being
too easy or too hard for the planner.

Held-out missions use seeds from 1,000,000 up, and training uses seeds below that. The
two sets also word their messages differently.

## A model at the controls

The [LLM pilot](../eval/roverops_eval/pilots/llm.py) gives a Claude model the same lines
every other pilot gets. Its [instructions](../eval/roverops_eval/pilots/llm_prompt.md) are
the rules of the world, the same for every mission. They say that an instrument can fail
while reporting `nominal`. They don't say when it has, or how to tell.

What counts as the model's failure, and what stops the run instead:

| What happens | Result |
| --- | --- |
| A reply is cut off or refused | Mission failed, never asked again |
| A reply calls no tool | Two reminders per mission, then failed |
| A command makes no sense | The model sees the error, and it costs a turn |
| 80 turns are used up | Mission failed |
| The API is busy or a connection drops | Same request again, up to 6 tries, logged |
| The API can't be reached, or another model answers | The whole run stops with an error |
| The next request could pass the spending cap | The whole run stops before sending it |

A stopped run is never scored and nothing takes the model's place. The same command
continues it. Finished missions stay finished, and a mission that was cut short starts
over. Published results list those.

Rules that protect the score:

- **Practice first.** Six new missions from training seeds, with the same prompt and
  settings, before the held-out set can be flown.
- **One held-out run per model.** Changing the prompt afterwards doesn't buy another.
- **Everything is logged.** Each mission's file has the git commit, the mission's hash, the
  exact model id the API returned, response ids, token counts, and every message both ways.
  That is enough to rebuild every request.
- **Tests can't leak into scores.** They use a script that calls itself "stand-in, not a
  model". Publishing accepts replies from the real API only, and only for all 60 missions.

The one-run rule lives in the log folder on the machine that flew, so it guards against
mistakes, not against someone set on cheating.
