#include "roverops/link.hpp"

#include <cmath>
#include <stdexcept>
#include <utility>

namespace roverops {

Link::Link(double delay_s) : delay_s_(delay_s) {
    if (!std::isfinite(delay_s) || delay_s < 0.0 || delay_s > 60.0)
        throw std::invalid_argument("Signal delay must be between 0 and 60 seconds");
}

// Simulation time is a sum of small steps, so allow for rounding at the exact moment of arrival.
bool Link::landed(double sent_s, double now_s) const { return sent_s + delay_s_ <= now_s + 1e-6; }

void Link::send(double now_s, Command command) { uplink_.push_back({now_s, command}); }

std::vector<Command> Link::arrivals(double now_s) {
    std::vector<Command> due;
    while (!uplink_.empty() && landed(uplink_.front().at_s, now_s)) {
        due.push_back(uplink_.front().value);
        uplink_.pop_front();
    }
    return due;
}

void Link::report(double now_s, Observation observation) {
    downlink_.push_back({now_s, std::move(observation)});
}

const Observation& Link::received(double now_s) {
    if (downlink_.empty())
        throw std::logic_error("The rover has not reported yet");
    // Drop a report once a newer one has landed, so memory stays bounded by the delay.
    while (downlink_.size() > 1 && landed(downlink_[1].at_s, now_s))
        downlink_.pop_front();
    return downlink_.front().value;
}

} // namespace roverops
