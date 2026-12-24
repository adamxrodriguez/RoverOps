#include "roverops/protocol.hpp"
#include <doctest.h>
#include <limits>

using namespace roverops;
using namespace std::chrono_literals;
namespace {
void drive(Rover& rover, Position target) {
    REQUIRE(rover.apply({CommandType::set_velocity, 3.0}).ok);
    REQUIRE(rover.apply({CommandType::set_waypoint, 0, target}).ok);
    REQUIRE(rover.apply({CommandType::start}).ok);
    for (int i = 0; i < 20000 && rover.state().mode == Mode::navigating; ++i)
        rover.step(20ms);
}
void wait(Rover& rover, double seconds) {
    for (int i = 0; i < static_cast<int>(seconds * 50 + 0.5); ++i)
        rover.step(20ms);
}
double error(const Rover& rover) {
    return distance(rover.state().position, rover.truth().position);
}
Fault drift(double x, double y = 0, double at_s = 0) {
    return {FaultKind::odometry_drift, at_s, {x, y}};
}
} // namespace

TEST_CASE("drift makes the rover confident and wrong") {
    Rover rover({}, {}, {drift(0.06)});
    drive(rover, {0, 100});
    CHECK(rover.state().mode == Mode::arrived); // It believes it got there.
    CHECK(distance(rover.state().position, {0, 100}) <= 0.15);
    CHECK(error(rover) == doctest::Approx(6).epsilon(0.05)); // It is about 6 m away.
}

TEST_CASE("localizing takes 20 s standing still and fixes the estimate") {
    Rover rover({}, {}, {drift(0.06)});
    drive(rover, {0, 100});
    REQUIRE(rover.apply({CommandType::localize}).ok);
    CHECK(rover.state().mode == Mode::localizing);
    CHECK_FALSE(rover.apply({CommandType::start}).ok);
    wait(rover, 19.9);
    CHECK(rover.state().mode == Mode::localizing);
    CHECK(error(rover) > 5);
    wait(rover, 0.1);
    CHECK(rover.state().mode == Mode::idle); // Not "arrived": the fix shows it never was.
    CHECK(error(rover) < 0.01);
    // The waypoint survives, so start finishes the job.
    REQUIRE(rover.apply({CommandType::start}).ok);
    wait(rover, 20);
    CHECK(distance(rover.truth().position, {0, 100}) < 1);
}

TEST_CASE("a rover that trusts its drifted estimate can hit a rock it steered around") {
    const World world{{{HazardKind::rock, {-5, 85}, 3}}};
    Rover healthy({}, world);
    drive(healthy, {0, 100});
    CHECK(healthy.state().mode == Mode::arrived);
    Rover drifting({}, world, {drift(0.06)});
    drive(drifting, {0, 100});
    CHECK(drifting.state().mode == Mode::crashed);
}

TEST_CASE("sand slows the rover where it really is, not where it thinks it is") {
    // Late in this drive the rover is about 3 m left of the line it believes it is on.
    const World world{{{HazardKind::sand, {-8, 85}, 5}}};
    Rover clear({}, {}, {drift(0.06)});
    Rover sandy({}, world, {drift(0.06)});
    drive(clear, {0, 100});
    drive(sandy, {0, 100});
    CHECK(sandy.truth().battery_percent < clear.truth().battery_percent);
}

TEST_CASE("localize keeps a paused mission and survives an emergency stop") {
    Rover rover({}, {}, {drift(0.05)});
    REQUIRE(rover.apply({CommandType::set_waypoint, 0, {30, 0}}).ok);
    REQUIRE(rover.apply({CommandType::start}).ok);
    CHECK_FALSE(rover.apply({CommandType::localize}).ok); // Still moving.
    wait(rover, 5);
    REQUIRE(rover.apply({CommandType::pause}).ok);
    REQUIRE(rover.apply({CommandType::localize}).ok);
    wait(rover, 10);
    REQUIRE(rover.apply({CommandType::emergency_stop}).ok);
    CHECK_FALSE(rover.apply({CommandType::localize}).ok);
    wait(rover, 60); // The clock on the fix does not run while stopped.
    CHECK(error(rover) > 0.01);
    REQUIRE(rover.apply({CommandType::resume}).ok);
    CHECK(rover.state().mode == Mode::localizing);
    wait(rover, 10);
    CHECK(rover.state().mode == Mode::paused);
    CHECK(error(rover) < 0.01);
    REQUIRE(rover.apply({CommandType::resume}).ok);
    CHECK(rover.state().mode == Mode::navigating);
}

TEST_CASE("drift starts on time, and bad faults are rejected") {
    Rover rover({}, {}, {drift(0.06, 0, 1000)});
    drive(rover, {0, 50});
    CHECK(error(rover) == 0);
    CHECK_THROWS_AS(Rover({}, {}, {drift(0.6)}), std::invalid_argument);
    CHECK_THROWS_AS(Rover({}, {}, {drift(0.1, 0, -1)}), std::invalid_argument);
    CHECK_THROWS_AS(Rover({}, {}, {drift(std::numeric_limits<double>::quiet_NaN())}),
                    std::invalid_argument);
    CHECK(parse_command({{"command", "localize"}}).type == CommandType::localize);
}

TEST_CASE("a stuck gauge keeps reading full while the real battery dies") {
    DynamicsConfig config;
    config.motion_drain_percent_per_m = 2; // 50 m on a full charge.
    Rover rover(config, {}, {{FaultKind::battery_stuck, 5, {}, true}});
    drive(rover, {0, 100});
    CHECK(rover.state().mode == Mode::depleted);
    CHECK(rover.truth().battery_percent == 0);
    CHECK(rover.state().battery_percent > 80);
    CHECK_FALSE(rover.apply({CommandType::start}).ok);
}

TEST_CASE("loud faults mark their sensor degraded, silent faults do not") {
    const auto health = [](const Rover& rover, std::size_t sensor) {
        return to_string(rover.state().sensors.at(sensor).health);
    };
    for (const auto kind : {FaultKind::odometry_drift, FaultKind::battery_stuck}) {
        const std::size_t sensor = kind == FaultKind::odometry_drift ? 0 : 2;
        Rover loud({}, {}, {{kind, 1, {0.05, 0}, false}});
        Rover silent({}, {}, {{kind, 1, {0.05, 0}, true}});
        CHECK(health(loud, sensor) == "nominal"); // The fault has not started yet.
        wait(loud, 2);
        wait(silent, 2);
        CHECK(health(loud, sensor) == "degraded");
        CHECK(health(silent, sensor) == "nominal");
        CHECK(health(loud, 1) == "nominal"); // The IMU is untouched.
    }
}

TEST_CASE("a silent fault leaves nothing in telemetry that names it") {
    Rover rover({}, {}, {{FaultKind::odometry_drift, 0, {0.05, 0}, true}});
    drive(rover, {0, 20});
    const auto text = telemetry_json({rover.state(), 1, 1, 0}).dump();
    for (const auto* word : {"drift", "fault", "degraded", "silent", "truth"})
        CHECK(text.find(word) == std::string::npos);
}
