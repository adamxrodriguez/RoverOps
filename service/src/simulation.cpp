#include "roverops/simulation.hpp"
#include <stdexcept>
#include <utility>

namespace roverops {
Simulation::Simulation(DynamicsConfig config, int tick_hz, Scenario scenario)
    : rover_(config, std::move(scenario.world), std::move(scenario.faults)),
      link_(scenario.signal_delay_s) {
    if (tick_hz < 10 || tick_hz > 200)
        throw std::invalid_argument("tick_hz must be between 10 and 200");
    period_ = std::chrono::nanoseconds(1'000'000'000 / tick_hz);
    publish();
    // Start only after every member has been initialized. Capturing this is borrowing, not
    // ownership.
    worker_ = std::jthread([this](std::stop_token stop) { run(stop); });
}

Simulation::~Simulation() {
    // jthread also joins automatically. Explicit shutdown makes the lifetime contract visible.
    worker_.request_stop();
    if (worker_.joinable())
        worker_.join();
}

Snapshot Simulation::snapshot() const {
    const std::lock_guard lock(mutex_);
    // Copy while locked. Returning a reference here would expose mutable data after unlocking.
    return {visible_.state, sequence_, timestamp_unix_ms_, timing_overruns_,
            visible_.command_error};
}

CommandResult Simulation::command(const Command& command) {
    const std::lock_guard lock(mutex_);
    if (link_.delay_s() > 0.0) {
        if (link_.in_flight() >= 64) // Keep memory bounded, like every other queue here.
            return {false, "link_busy", "Too many commands are already on their way"};
        // Nobody knows yet whether the rover will accept it. A refusal comes back by telemetry.
        link_.send(rover_.state().simulation_time_s, command);
        return {true, "ok", "Command sent; it reaches the rover after the signal delay"};
    }
    auto result = rover_.apply(command);
    if (result.ok)
        publish();
    return result;
}

void Simulation::publish() {
    const double now_s = rover_.state().simulation_time_s;
    link_.report(now_s, {rover_.state(), command_error_});
    visible_ = link_.received(now_s);
    ++sequence_;
    // Stamp the moment the report was made, not the moment it arrived.
    const std::chrono::duration<double> age(now_s - visible_.state.simulation_time_s);
    timestamp_unix_ms_ = std::chrono::duration_cast<std::chrono::milliseconds>(
                             std::chrono::system_clock::now().time_since_epoch() - age)
                             .count();
}

void Simulation::run(std::stop_token stop) {
    auto next = std::chrono::steady_clock::now() + period_;
    while (!stop.stop_requested()) {
        std::this_thread::sleep_until(next);
        if (stop.stop_requested())
            break;
        const auto now = std::chrono::steady_clock::now();
        {
            const std::lock_guard lock(mutex_);
            for (const auto& command : link_.arrivals(rover_.state().simulation_time_s)) {
                const auto result = rover_.apply(command);
                command_error_ = result.ok ? "" : result.message;
            }
            rover_.step(period_);
            if (now > next + period_)
                ++timing_overruns_;
            publish();
        } // RAII unlocks here, including on exceptions; no manual unlock pairs.
        next += period_;
        if (next < now)
            next = now + period_; // Do not spin through an unbounded catch-up backlog.
    }
}
} // namespace roverops
