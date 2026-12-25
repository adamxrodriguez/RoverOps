#include "roverops/episode.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <utility>

namespace roverops {
namespace {
constexpr std::chrono::duration<double> step{0.02};
constexpr int ticks_per_report = 5; // 10 reports per second, like the live server.
bool at_rest(Mode mode) {
    return mode != Mode::navigating && mode != Mode::returning_home && mode != Mode::localizing;
}
} // namespace

Episode::Episode(Mission mission)
    : mission_(std::move(mission)),
      rover_(mission_.dynamics(), mission_.scenario.world, mission_.scenario.faults),
      link_(mission_.scenario.signal_delay_s), entered_(mission_.sites.size()),
      present_(mission_.sites.size()) {
    mission_.validate();
    report();
}

void Episode::act(const std::vector<Command>& commands, double wait_s, bool until_stopped) {
    if (!std::isfinite(wait_s) || wait_s < 0.0)
        throw std::invalid_argument("wait_s must be zero or more");
    const double start = now_s();
    for (const auto& command : commands)
        link_.send(start, command);
    const auto messages = inbox_.size();
    // A report taken after this moment shows a rover that has the commands.
    const double obeyed = start + link_.delay_s() + 0.1;
    while (!over() && now_s() < start + wait_s - 1e-6) {
        tick();
        if (inbox_.size() > messages)
            break;
        if (until_stopped && seen_state_.simulation_time_s >= obeyed - 1e-6 &&
            at_rest(seen_state_.mode))
            break;
    }
}

PilotView Episode::look() {
    PilotView view{
        now_s(), seen_state_, {}, std::exchange(inbox_, {}), std::exchange(refusals_, {})};
    for (const auto& [hazard, rock] : seen_rocks_) {
        (void)hazard;
        view.rocks.push_back(rock);
    }
    seen_rocks_.clear();
    return view;
}

bool Episode::over() const {
    return rover_.state().mode == Mode::crashed || rover_.truth().battery_percent <= 0.0 ||
           now_s() >= mission_.time_limit_s - 1e-6;
}

void Episode::tick() {
    for (const auto& command : link_.arrivals(now_s())) {
        const auto result = rover_.apply(command);
        if (!result.ok)
            refused_ += (refused_.empty() ? "" : "; ") + result.message;
    }
    rover_.step(step);
    record_visits();
    while (next_update_ < mission_.updates.size() &&
           now_s() >= mission_.updates[next_update_].at_s - 1e-6)
        inbox_.push_back(mission_.updates[next_update_++]);
    if (++ticks_ % ticks_per_report == 0)
        report();
}

void Episode::record_visits() {
    const bool stopped = rover_.state().velocity_mps < 0.05;
    for (std::size_t i = 0; i < mission_.sites.size(); ++i) {
        // Judged by true position: being sure you are there is not the same as being there.
        if (distance(rover_.truth().position, mission_.sites[i].position) > visit_radius_m) {
            entered_[i].reset();
            present_[i] = false;
            continue;
        }
        if (!entered_[i])
            entered_[i] = now_s();
        if (stopped && !present_[i]) {
            present_[i] = true;
            visits_.push_back({i, *entered_[i], now_s()});
        }
    }
}

std::vector<SeenRock> Episode::rocks_in_range() const {
    const auto& truth = rover_.truth().position;
    const auto& belief = rover_.state().position;
    std::vector<SeenRock> rocks;
    const auto& hazards = mission_.scenario.world.hazards;
    for (std::size_t i = 0; i < hazards.size(); ++i) {
        const auto& [kind, center, radius_m] = hazards[i];
        if (kind == HazardKind::rock && distance(truth, center) - radius_m <= sensor_range_m)
            rocks.push_back(
                {i,
                 {center.x_m - truth.x_m + belief.x_m, center.y_m - truth.y_m + belief.y_m},
                 radius_m});
    }
    return rocks;
}

void Episode::report() {
    link_.report(now_s(), {rover_.state(), std::exchange(refused_, {}), rocks_in_range()});
    const auto& received = link_.received(now_s());
    const bool first = ticks_ == 0;
    if (!first && received.state.simulation_time_s <= seen_state_.simulation_time_s)
        return; // Nothing new has landed yet.
    seen_state_ = received.state;
    for (const auto& rock : received.rocks)
        seen_rocks_[rock.hazard] = rock;
    if (!received.command_error.empty())
        refusals_.push_back(received.command_error);
}

} // namespace roverops
