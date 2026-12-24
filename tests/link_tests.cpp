#include "roverops/link.hpp"
#include <doctest.h>
#include <limits>

using namespace roverops;
using namespace std::chrono_literals;
namespace {
Observation at(double x) {
    Observation observation;
    observation.state.position.x_m = x;
    return observation;
}
} // namespace

TEST_CASE("commands land after the delay, in the order they were sent") {
    Link link(5);
    link.send(10.0, {CommandType::set_velocity, 1.0});
    link.send(10.0, {CommandType::start});
    link.send(12.0, {CommandType::pause});
    CHECK(link.arrivals(14.98).empty());
    const auto first = link.arrivals(15.0);
    REQUIRE(first.size() == 2);
    CHECK(first[0].type == CommandType::set_velocity);
    CHECK(first[1].type == CommandType::start);
    CHECK(link.arrivals(15.0).empty()); // Delivered once.
    CHECK(link.arrivals(100.0).size() == 1);
}

TEST_CASE("the operator sees the rover as it was one delay ago") {
    Link link(2);
    for (int second = 0; second <= 10; ++second)
        link.report(second, at(second));
    CHECK(link.received(10).state.position.x_m == 8);
    CHECK(link.received(10.5).state.position.x_m == 8);
    CHECK(link.received(11).state.position.x_m == 9);
}

TEST_CASE("before the first report lands, the operator has the opening state") {
    Link link(30);
    CHECK_THROWS_AS((void)link.received(0), std::logic_error);
    link.report(0, at(1));
    link.report(1, at(2));
    CHECK(link.received(1).state.position.x_m == 1);
}

TEST_CASE("no delay means no difference") {
    Link link;
    link.send(3, {CommandType::start});
    CHECK(link.arrivals(3).size() == 1);
    link.report(3, at(1));
    link.report(3.02, at(2));
    CHECK(link.received(3.02).state.position.x_m == 2);
}

TEST_CASE("a stop command sent at a rock lands too late to help") {
    // 3 m/s with a 10 s delay: the rover covers 30 m before the stop arrives.
    Rover rover({}, {{{HazardKind::rock, {60, 0}, 3}}});
    REQUIRE(rover.apply({CommandType::set_velocity, 3}).ok);
    REQUIRE(rover.apply({CommandType::set_waypoint, 0, {100, 0}}).ok);
    REQUIRE(rover.apply({CommandType::start}).ok);
    Link link(10);
    bool sent = false;
    for (int i = 0; i < 3000 && rover.state().mode == Mode::navigating; ++i) {
        const double now = rover.state().simulation_time_s;
        if (!sent && rover.state().position.x_m > 40) { // 16.6 m short of the rock.
            link.send(now, {CommandType::emergency_stop});
            sent = true;
        }
        for (const auto& command : link.arrivals(now))
            (void)rover.apply(command);
        rover.step(20ms);
    }
    CHECK(sent);
    CHECK(rover.state().mode == Mode::crashed);
}

TEST_CASE("impossible delays are rejected") {
    for (const double delay : {-1.0, 61.0, std::numeric_limits<double>::quiet_NaN()})
        CHECK_THROWS_AS(Link{delay}, std::invalid_argument);
}
