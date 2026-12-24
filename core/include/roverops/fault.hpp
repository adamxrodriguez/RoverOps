#pragma once

#include "roverops/world.hpp"

namespace roverops {

enum class FaultKind { odometry_drift };

struct Fault {
    FaultKind kind{FaultKind::odometry_drift};
    double at_s{};          // Simulation time when the fault begins.
    Position drift_per_m{}; // Error added to the position estimate for each meter driven.
    void validate() const;
};

} // namespace roverops
