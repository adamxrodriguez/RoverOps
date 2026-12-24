#include "roverops/protocol.hpp"
#include <doctest.h>
#include <thread>

using namespace roverops;
using namespace std::chrono_literals;

TEST_CASE("commands in flight are limited") {
    Scenario scenario;
    scenario.signal_delay_s = 60;
    Simulation simulation({}, 50, scenario);
    for (int i = 0; i < 64; ++i)
        REQUIRE(simulation.command({CommandType::pause}).ok);
    CHECK(simulation.command({CommandType::pause}).code == "link_busy");
}

TEST_CASE("a delayed simulation answers late, and reports refusals by telemetry") {
    Scenario scenario;
    scenario.signal_delay_s = 0.3;
    Simulation simulation({}, 100, scenario);
    // Start without a waypoint is refused, but only the rover knows that, and it is 0.3 s away.
    CHECK(simulation.command({CommandType::start}).ok);
    CHECK(simulation.snapshot().command_error.empty());
    std::this_thread::sleep_for(150ms);
    CHECK(simulation.snapshot().command_error.empty());
    const auto deadline = std::chrono::steady_clock::now() + 5s;
    while (simulation.snapshot().command_error.empty() &&
           std::chrono::steady_clock::now() < deadline)
        std::this_thread::sleep_for(10ms);
    const auto late = simulation.snapshot();
    CHECK_FALSE(late.command_error.empty());
    CHECK(late.state.simulation_time_s >= 0.29);
    CHECK(telemetry_json(late).at("warnings").dump().find("refused on arrival") !=
          std::string::npos);
}
