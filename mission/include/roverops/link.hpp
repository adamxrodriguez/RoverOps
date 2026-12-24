#pragma once

#include "roverops/rover.hpp"
#include <cstddef>
#include <deque>
#include <string>
#include <vector>

namespace roverops {

// What the operator receives: the rover's report, plus why its last command was refused, if so.
struct Observation {
    RoverState state;
    std::string command_error;
};

// A radio link with a fixed one-way delay. It runs on simulation time that the caller passes in,
// so it has no clock and no threads, and the same calls always give the same answers.
class Link {
  public:
    explicit Link(double delay_s = 0.0);
    [[nodiscard]] double delay_s() const noexcept { return delay_s_; }

    // Operator to rover.
    void send(double now_s, Command command);
    [[nodiscard]] std::size_t in_flight() const noexcept { return uplink_.size(); }
    [[nodiscard]] std::vector<Command> arrivals(double now_s); // Due by now, in the order sent.

    // Rover to operator.
    void report(double now_s, Observation observation);
    // The newest report old enough to have arrived. Before the first one lands, this is the
    // oldest report known: the state the operator was briefed on.
    [[nodiscard]] const Observation& received(double now_s);

  private:
    template <typename T> struct Sent {
        double at_s;
        T value;
    };
    [[nodiscard]] bool landed(double sent_s, double now_s) const;
    double delay_s_;
    std::deque<Sent<Command>> uplink_;
    std::deque<Sent<Observation>> downlink_;
};

} // namespace roverops
