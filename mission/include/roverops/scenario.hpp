#pragma once

#include "roverops/fault.hpp"
#include "roverops/world.hpp"
#include <vector>

namespace roverops {

// Everything that makes a run hard. The default is Phase 1's empty, honest world.
struct Scenario {
    World world;
    std::vector<Fault> faults;
    double signal_delay_s{};
};

} // namespace roverops
