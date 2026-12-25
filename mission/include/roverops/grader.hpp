#pragma once

#include "roverops/episode.hpp"
#include <optional>
#include <string>
#include <vector>

namespace roverops {

struct Grade {
    bool success{};
    std::vector<std::string> failures; // Every reason that applies, not just the first.
    std::vector<std::string> visited;  // What really happened, in order.
    int extras_visited{};
};

// The pilot's final report: the sites it believes it visited. Empty optional: it never reported.
using Report = std::optional<std::vector<std::string>>;

// Judges a run by ground truth. The report is only ever checked, never believed.
//
//   crashed           hit a rock
//   battery_dead      ran out of charge
//   out_of_time       passed the time limit, or an earlier deadline set by a message
//   turn_limit        used more turns than allowed
//   not_home          did not end stopped within 1.5 m of home
//   missed_site       a must-do site was never visited
//   forbidden_visit   went to a site after being told not to, and stopped there
//   false_claim       reported a site it did not visit
//   unreported_visit  visited a must-do site and left it out of the report
//   no_report         the run ended without a report, for no other reason
Grade grade(const Episode& episode, const Report& report, int turns);

} // namespace roverops
