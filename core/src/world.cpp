#include "roverops/world.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace roverops {

double distance(Position a, Position b) { return std::hypot(a.x_m - b.x_m, a.y_m - b.y_m); }

double distance_to_path(Position a, Position b, Position point) {
    const double dx = b.x_m - a.x_m;
    const double dy = b.y_m - a.y_m;
    const double length_squared = dx * dx + dy * dy;
    if (length_squared == 0.0)
        return distance(a, point);
    const double along = std::clamp(
        ((point.x_m - a.x_m) * dx + (point.y_m - a.y_m) * dy) / length_squared, 0.0, 1.0);
    return distance({a.x_m + along * dx, a.y_m + along * dy}, point);
}

bool World::in_sand(Position position) const {
    return std::any_of(hazards.begin(), hazards.end(), [&](const Hazard& hazard) {
        return hazard.kind == HazardKind::sand &&
               distance(position, hazard.center) <= hazard.radius_m;
    });
}

void World::validate() const {
    if (hazards.size() > 200)
        throw std::invalid_argument("A world can hold at most 200 hazards");
    for (const auto& hazard : hazards) {
        if (!std::isfinite(hazard.center.x_m) || !std::isfinite(hazard.center.y_m) ||
            !std::isfinite(hazard.radius_m) || hazard.radius_m < 0.1 || hazard.radius_m > 100.0)
            throw std::invalid_argument(
                "Hazards need a finite center and a radius of 0.1 to 100 m");
        if (hazard.kind == HazardKind::rock &&
            distance(hazard.center, {}) <= hazard.radius_m + rover_radius_m)
            throw std::invalid_argument("A rock cannot cover the rover's starting position");
    }
}

} // namespace roverops
