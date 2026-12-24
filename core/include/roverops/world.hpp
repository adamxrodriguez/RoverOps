#pragma once

#include <vector>

namespace roverops {

struct Position {
    double x_m{};
    double y_m{};
};
double distance(Position a, Position b);
// Distance from a point to the segment a-b, so a fast rover cannot skip over a small rock.
double distance_to_path(Position a, Position b, Position point);

inline constexpr double rover_radius_m = 0.4;
inline constexpr double sand_speed_factor = 0.4;
inline constexpr double sand_drain_factor = 4.0;

enum class HazardKind { rock, sand };

struct Hazard {
    HazardKind kind{HazardKind::rock};
    Position center;
    double radius_m{1.0};
};

struct World {
    std::vector<Hazard> hazards;
    // Overlapping patches count once: sand is sand, however many circles describe it.
    [[nodiscard]] bool in_sand(Position position) const;
    void validate() const;
};

} // namespace roverops
