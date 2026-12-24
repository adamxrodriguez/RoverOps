#include "roverops/protocol.hpp"
#include <doctest.h>
#include <filesystem>
#include <fstream>
#include <thread>

using namespace roverops;
using namespace std::chrono_literals;
using nlohmann::json;
namespace {
AppConfig load(const json& scenario) {
    const auto path = std::filesystem::temp_directory_path() / "roverops-scenario-test.json";
    std::ofstream(path) << json{{"scenario", scenario}};
    return load_config(path);
}
void go(Rover& rover, Position target) {
    if (rover.state().mode == Mode::crashed)
        return;
    REQUIRE(rover.apply({CommandType::set_velocity, 2.0}).ok);
    REQUIRE(rover.apply({CommandType::set_waypoint, 0, target}).ok);
    REQUIRE(rover.apply({CommandType::start}).ok);
    for (int i = 0; i < 20000 && rover.state().mode == Mode::navigating; ++i)
        rover.step(20ms);
}
void localize(Rover& rover) {
    REQUIRE(rover.apply({CommandType::localize}).ok);
    while (rover.state().mode == Mode::localizing)
        rover.step(20ms);
}
constexpr Position goal{40, 22};
} // namespace

TEST_CASE("the default config, which the public demo uses, has nothing hard in it") {
    const auto config = load_config("config/rover.json");
    CHECK(config.scenario.world.hazards.empty());
    CHECK(config.scenario.faults.empty());
    CHECK(config.scenario.signal_delay_s == 0);
}

TEST_CASE("a public demo refuses rocks") {
    auto config = load_config("config/hard.json");
    config.allowed_origins = {"https://rover.example.com"};
    CHECK_NOTHROW(config.validate());
    config.public_demo = true;
    CHECK_THROWS_AS(config.validate(), std::invalid_argument);
}

TEST_CASE("the hard course punishes a straight line and rewards a careful route") {
    const auto config = load_config("config/hard.json");
    const auto& [world, faults, delay] = config.scenario;
    CHECK(delay == 4);
    Rover direct(config.dynamics, world, faults);
    go(direct, goal);
    CHECK(direct.state().mode == Mode::crashed);

    Rover careful(config.dynamics, world, faults);
    for (const auto stop : {Position{16, 2}, Position{20, 8}, goal}) {
        go(careful, stop);
        localize(careful);
    }
    go(careful, goal); // Drive off whatever error the last fix revealed.
    CHECK(careful.state().mode == Mode::arrived);
    CHECK(distance(careful.truth().position, goal) < 1.5);
    for (const auto stop : {Position{20, 8}, Position{16, 2}, Position{0, 0}}) {
        go(careful, stop);
        localize(careful);
    }
    CHECK(distance(careful.truth().position, {}) < 1.5);
    CHECK(careful.truth().battery_percent > 2);
    CHECK(careful.truth().battery_percent < 15);
}

TEST_CASE("the operator is told about hazards and delay, never about faults") {
    const auto text = public_config_json(load_config("config/hard.json")).dump();
    CHECK(text.find("rock") != std::string::npos);
    CHECK(text.find("signal_delay_s") != std::string::npos);
    for (const auto* word : {"fault", "drift", "silent", "per_m"})
        CHECK(text.find(word) == std::string::npos);
}

TEST_CASE("scenarios reject mistakes instead of ignoring them") {
    const json rock{{"kind", "rock"}, {"x_m", 9}, {"y_m", 9}, {"radius_m", 2}};
    CHECK(load({{"hazards", {rock}}}).scenario.world.hazards.size() == 1);
    auto typo = rock;
    typo["raduis_m"] = 3;
    auto lava = rock;
    lava["kind"] = "lava";
    auto missing = rock;
    missing.erase("radius_m");
    for (const auto& bad : {typo, lava, missing})
        CHECK_THROWS_AS(load({{"hazards", {bad}}}), std::invalid_argument);
    CHECK_THROWS_AS(load({{"hazards", 3}}), std::invalid_argument);
    CHECK_THROWS_AS(load({{"signal_delay_s", 90}}), std::invalid_argument);
    CHECK_THROWS_AS(load({{"weather", "bad"}}), std::invalid_argument);
    // A gauge does not drift, so drift fields on it are a mistake.
    CHECK_THROWS_AS(
        load({{"faults", {{{"kind", "battery_stuck"}, {"at_s", 1}, {"x_per_m", 0.1}}}}}),
        std::invalid_argument);
}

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
