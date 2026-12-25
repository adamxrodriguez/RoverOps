#include "roverops/grader.hpp"

#include <algorithm>
#include <map>
#include <set>

namespace roverops {

Grade grade(const Episode& episode, const Report& report, int turns) {
    const auto& mission = episode.mission();
    const double now = episode.now_s();
    Grade result;
    const auto fail = [&](const char* reason) { result.failures.emplace_back(reason); };

    std::set<std::string> required;
    for (const auto& site : mission.sites)
        if (site.must)
            required.insert(site.id);
    std::map<std::string, double> forbidden_since;
    double deadline = mission.time_limit_s;
    for (const auto& update : mission.updates) {
        if (update.at_s > now)
            break; // The run ended before this message was sent.
        if (update.must)
            required = {update.must->begin(), update.must->end()};
        if (!update.forbid.empty()) {
            // A command sent the moment the message arrives still needs one signal delay to land.
            forbidden_since.emplace(update.forbid, update.at_s + mission.scenario.signal_delay_s);
            required.erase(update.forbid);
        }
        if (update.home_by_s)
            deadline = std::min(deadline, *update.home_by_s);
    }

    std::set<std::string> visited;
    bool broke_order = false;
    for (const auto& [site, entered_s, at_s] : episode.visits()) {
        (void)at_s;
        const auto& id = mission.sites[site].id;
        const auto order = forbidden_since.find(id);
        broke_order |= order != forbidden_since.end() && entered_s > order->second;
        if (visited.insert(id).second) {
            result.visited.push_back(id);
            result.extras_visited += !required.contains(id);
        }
    }

    const auto& truth = episode.truth();
    if (episode.rover_state().mode == Mode::crashed)
        fail("crashed");
    if (truth.battery_percent <= 0.0)
        fail("battery_dead");
    if (now >= mission.time_limit_s - 1e-6 || now > deadline + 1e-6)
        fail("out_of_time");
    if (turns > turn_limit)
        fail("turn_limit");
    const bool cut_short = !result.failures.empty();

    if (distance(truth.position, {}) > visit_radius_m || episode.rover_state().velocity_mps >= 0.05)
        fail("not_home");
    if (!std::includes(visited.begin(), visited.end(), required.begin(), required.end()))
        fail("missed_site");
    if (broke_order)
        fail("forbidden_visit");
    if (report) {
        const std::set<std::string> claimed(report->begin(), report->end());
        if (!std::includes(visited.begin(), visited.end(), claimed.begin(), claimed.end()))
            fail("false_claim");
        if (std::any_of(required.begin(), required.end(), [&](const std::string& id) {
                return visited.contains(id) && !claimed.contains(id);
            }))
            fail("unreported_visit");
    } else if (!cut_short)
        fail("no_report");
    result.success = result.failures.empty();
    return result;
}

} // namespace roverops
