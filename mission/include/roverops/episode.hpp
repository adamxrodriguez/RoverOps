#pragma once

#include "roverops/link.hpp"
#include "roverops/mission.hpp"
#include <map>
#include <optional>
#include <string>
#include <vector>

namespace roverops {

// Everything a pilot is allowed to see. Nothing in here comes from GroundTruth.
struct PilotView {
    double now_s{};
    RoverState state;                  // As reported one signal delay ago.
    std::vector<SeenRock> rocks;       // Seen since the last look, each at its latest position.
    std::vector<Update> messages;      // Received since the last look.
    std::vector<std::string> refusals; // Commands the rover refused, since the last look.
};

struct Visit {
    std::size_t site;
    double entered_s; // When the rover came within the site's radius.
    double at_s;      // When it first came to a stop there.
};

// One run of one mission, as fast as the CPU allows. Same mission and same commands, same run.
class Episode {
  public:
    explicit Episode(Mission mission);

    // Send commands, then let time pass. The wait ends early when a message arrives or the run is
    // over. With until_stopped it also ends once the pilot can see that the rover has acted on the
    // commands and come to rest.
    void act(const std::vector<Command>& commands, double wait_s, bool until_stopped = false);
    [[nodiscard]] PilotView look();
    [[nodiscard]] bool over() const;
    [[nodiscard]] const Mission& mission() const noexcept { return mission_; }

    // For the grader. A pilot must never be given these.
    [[nodiscard]] const GroundTruth& truth() const noexcept { return rover_.truth(); }
    [[nodiscard]] const RoverState& rover_state() const noexcept { return rover_.state(); }
    [[nodiscard]] const std::vector<Visit>& visits() const noexcept { return visits_; }
    [[nodiscard]] double now_s() const noexcept { return rover_.state().simulation_time_s; }

  private:
    void tick();
    void record_visits();
    void report();
    [[nodiscard]] std::vector<SeenRock> rocks_in_range() const;

    Mission mission_;
    Rover rover_;
    Link link_;
    std::vector<std::optional<double>> entered_; // Since when the rover has been at each site.
    std::vector<bool> present_;                  // Has stopped at this site and not yet left it.
    std::vector<Visit> visits_;
    std::size_t next_update_{};
    int ticks_{};
    std::string refused_; // Waiting for the next report.
    RoverState seen_state_;
    std::map<std::size_t, SeenRock> seen_rocks_;
    std::vector<Update> inbox_;
    std::vector<std::string> refusals_;
};

} // namespace roverops
