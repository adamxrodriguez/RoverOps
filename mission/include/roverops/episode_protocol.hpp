#pragma once

#include "roverops/mission.hpp"
#include <iosfwd>

namespace roverops {

struct ServeOptions {
    // Send each message's effect as data next to its text. Only the reference pilot, which exists
    // to prove missions are winnable, may use this. Results must say so.
    bool structured_updates{};
};

// Runs one mission over JSON lines, one object per line each way. The pilot is on the other side
// of a pipe, so the only things it can know are the lines printed here.
//
//   <- brief    the map, sites, budget and rules, with the first observation
//   -> act      {"type":"act","commands":[...],"wait_s":60,"until_stopped":true}
//   <- obs      or "error" for a line that made no sense, which still costs a turn
//   -> finish   {"type":"finish","visited":["A","B"]}
//   <- result   always the last line, and sent early if the run ends early
void serve_episode(const Mission& mission, std::istream& in, std::ostream& out,
                   ServeOptions options = {});

} // namespace roverops
