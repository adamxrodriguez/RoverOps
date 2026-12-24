#include "roverops/fault.hpp"

#include <cmath>
#include <stdexcept>

namespace roverops {

void Fault::validate() const {
    if (!std::isfinite(at_s) || at_s < 0.0)
        throw std::invalid_argument("A fault must start at a finite time of zero or later");
    // distance() is NaN for NaN input, so compare in the direction that rejects it.
    if (!(distance(drift_per_m, {}) <= 0.5))
        throw std::invalid_argument("Odometry drift must be at most 0.5 m per meter driven");
}

} // namespace roverops
