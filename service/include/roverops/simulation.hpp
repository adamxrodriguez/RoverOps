#pragma once

#include "roverops/link.hpp"
#include "roverops/scenario.hpp"
#include <cstdint>
#include <mutex>
#include <thread>

namespace roverops {
struct Snapshot {
    RoverState state;
    std::uint64_t sequence{};
    std::int64_t timestamp_unix_ms{};
    std::uint64_t timing_overruns{};
    std::string command_error{}; // Set when a delayed command was refused on arrival.
};

class Simulation {
  public:
    explicit Simulation(DynamicsConfig config = {}, int tick_hz = 50, Scenario scenario = {});
    ~Simulation();
    Simulation(const Simulation&) = delete;
    Simulation& operator=(const Simulation&) = delete;
    [[nodiscard]] Snapshot snapshot() const;
    [[nodiscard]] CommandResult command(const Command& command);

  private:
    void run(std::stop_token stop);
    void publish(); // Caller holds mutex_.
    // Declaration order is lifetime order. worker_ must be destroyed before the data it uses.
    mutable std::mutex mutex_;
    Rover rover_;
    Link link_;
    Observation visible_; // What has reached the operator so far.
    std::string command_error_;
    std::chrono::nanoseconds period_;
    std::uint64_t sequence_{};
    std::int64_t timestamp_unix_ms_{};
    std::uint64_t timing_overruns_{};
    std::jthread worker_;
};
} // namespace roverops
