#pragma once

#include "roverops/scenario.hpp"
#include "roverops/wire.hpp"
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace roverops {

inline constexpr double visit_radius_m = 1.5;  // Stop this close to a site to visit it.
inline constexpr double sensor_range_m = 12.0; // How far away a rock's edge can be seen.
inline constexpr int turn_limit = 80;
inline constexpr double mission_motion_drain_percent_per_m = 0.2;
inline constexpr double mission_idle_drain_percent_per_s = 0.01;

struct Site {
    std::string id;
    Position position;
    bool must{true}; // False marks an extra: worth a visit only if the battery allows.
};

// A message that arrives during the drive. The pilot gets the text. The grader uses the fields.
struct Update {
    double at_s{};
    std::string text;
    std::string forbid;                           // This site is now off limits.
    std::optional<std::vector<std::string>> must; // Replaces the whole must-do list.
    std::optional<double> home_by_s;              // A new, earlier deadline.
};

struct Mission {
    std::string id;
    int tier{1};
    double world_limit_m{100.0};
    double battery_percent{100.0};
    double time_limit_s{600.0};
    std::vector<Site> sites;
    Scenario scenario;
    std::vector<bool> mapped; // One per hazard. The pilot is not told about the others.
    std::vector<Update> updates;

    [[nodiscard]] DynamicsConfig dynamics() const;
    [[nodiscard]] bool map_complete() const;
    void validate() const;
};

Mission parse_mission(const nlohmann::json& input);
Mission load_mission(const std::filesystem::path& path);
nlohmann::json effect_json(const Update& update);

} // namespace roverops
