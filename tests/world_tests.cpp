#include "roverops/rover.hpp"
#include <doctest.h>
#include <limits>

using namespace roverops;
using namespace std::chrono_literals;
namespace {
void drive(Rover& rover, Position target, double speed = 3.0) {
    REQUIRE(rover.apply({CommandType::set_velocity, speed}).ok);
    REQUIRE(rover.apply({CommandType::set_waypoint, 0, target}).ok);
    REQUIRE(rover.apply({CommandType::start}).ok);
    for (int i = 0; i < 20000 && rover.state().mode == Mode::navigating; ++i)
        rover.step(20ms);
}
World rock(Position center, double radius) { return {{{HazardKind::rock, center, radius}}}; }
} // namespace

TEST_CASE("driving into a rock ends the mission at its edge") {
    Rover rover({}, rock({20, 0}, 3));
    drive(rover, {40, 0});
    CHECK(rover.state().mode == Mode::crashed);
    CHECK(rover.state().velocity_mps == 0);
    CHECK(rover.truth().position.x_m == doctest::Approx(20 - 3 - rover_radius_m).epsilon(0.01));
    CHECK_FALSE(rover.state().errors.empty());
}

TEST_CASE("a near miss is not a crash") {
    // The path runs along y = 0. The rock's edge is 0.5 m away and the rover's radius is 0.4 m.
    Rover rover({}, rock({20, 3.5}, 3));
    drive(rover, {40, 0});
    CHECK(rover.state().mode == Mode::arrived);
}

TEST_CASE("nothing moves a crashed rover, and an emergency stop does not hide the crash") {
    Rover rover({}, rock({10, 0}, 2));
    drive(rover, {20, 0});
    REQUIRE(rover.state().mode == Mode::crashed);
    const auto where = rover.truth().position;
    CHECK(rover.apply({CommandType::emergency_stop}).ok);
    CHECK(rover.state().mode == Mode::crashed);
    for (const auto type : {CommandType::start, CommandType::resume, CommandType::pause,
                            CommandType::return_home, CommandType::set_waypoint})
        CHECK_FALSE(rover.apply({type}).ok);
    for (int i = 0; i < 100; ++i)
        rover.step(20ms);
    CHECK(distance(where, rover.truth().position) == 0);
    CHECK(rover.state().mode == Mode::crashed);
}

TEST_CASE("a fast rover cannot jump over a small rock between steps") {
    DynamicsConfig fast;
    fast.max_velocity_mps = 20;
    fast.acceleration_mps2 = 10;
    // Steps are up to 2 m and the rock and rover together span 1 m, so checking only where each
    // step ends would miss about half of these.
    for (double x = 60; x < 62; x += 0.25) {
        Rover rover(fast, rock({x, 0}, 0.1));
        REQUIRE(rover.apply({CommandType::set_velocity, 20}).ok);
        REQUIRE(rover.apply({CommandType::set_waypoint, 0, {200, 0}}).ok);
        REQUIRE(rover.apply({CommandType::start}).ok);
        for (int i = 0; i < 1000 && rover.state().mode == Mode::navigating; ++i)
            rover.step(100ms);
        CHECK(rover.state().mode == Mode::crashed);
    }
}

TEST_CASE("worlds reject impossible hazards") {
    CHECK_THROWS_AS(Rover({}, rock({1, 0}, 2)), std::invalid_argument);
    CHECK_THROWS_AS(Rover({}, rock({50, 0}, 0)), std::invalid_argument);
    CHECK_THROWS_AS(Rover({}, rock({std::numeric_limits<double>::quiet_NaN(), 0}, 2)),
                    std::invalid_argument);
}
