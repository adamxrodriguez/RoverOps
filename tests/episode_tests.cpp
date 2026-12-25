#include "roverops/episode.hpp"
#include <doctest.h>
#include <limits>

using namespace roverops;
namespace {
Mission mission(std::vector<Site> sites = {{"A", {30, 0}, true}}) {
    Mission m;
    m.id = "test";
    m.sites = std::move(sites);
    return m;
}
void add_rock(Mission& m, Position center, double radius, bool mapped) {
    m.scenario.world.hazards.push_back({HazardKind::rock, center, radius});
    m.mapped.push_back(mapped);
}
std::vector<Command> drive_to(Position target, double speed = 3) {
    return {{CommandType::set_velocity, speed},
            {CommandType::set_waypoint, 0, target},
            {CommandType::start}};
}
} // namespace

TEST_CASE("the same mission and commands give exactly the same run") {
    const auto fly = [] {
        Episode episode(load_mission("missions/examples/trust-issues.json"));
        for (const auto target : {Position{8, -2}, Position{30, 2}, Position{34, 8}})
            episode.act(drive_to(target), 60, true);
        const auto view = episode.look();
        return std::tuple{view.now_s, view.state.position.x_m, episode.truth().position.y_m,
                          episode.truth().battery_percent, view.rocks.size()};
    };
    CHECK(fly() == fly());
}

TEST_CASE("stopping at a site is a visit, driving past it is not") {
    Episode past(mission());
    past.act(drive_to({60, 0}), 60, true);
    CHECK(past.look().state.mode == Mode::arrived);
    CHECK(past.visits().empty());
    Episode stop(mission());
    stop.act(drive_to({30, 0}), 60, true);
    REQUIRE(stop.visits().size() == 1);
    // Staying put, or shuffling around inside the circle, is still the same visit.
    stop.act(drive_to({30.8, 0}), 60, true);
    CHECK(stop.visits().size() == 1);
}

TEST_CASE("a visit is judged by where the rover is, not where it thinks it is") {
    auto m = mission({{"A", {0, 60}, true}});
    m.scenario.faults = {{FaultKind::odometry_drift, 0, {0.06, 0}, true}};
    Episode episode(m);
    episode.act(drive_to({0, 60}), 120, true);
    CHECK(episode.look().state.mode == Mode::arrived);
    CHECK(episode.visits().empty());
}

TEST_CASE("rocks show up only in range, whether or not they are on the map") {
    auto m = mission({{"A", {60, 0}, true}});
    add_rock(m, {40, 8}, 3, false);
    Episode episode(m);
    CHECK(episode.look().rocks.empty());
    episode.act(drive_to({20, 0}), 60, true);
    CHECK(episode.look().rocks.empty());
    episode.act(drive_to({32, 0}), 60, true);
    const auto rocks = episode.look().rocks;
    REQUIRE(rocks.size() == 1);
    CHECK(distance(rocks[0].center, {40, 8}) < 1e-9);
    CHECK(rocks[0].radius_m == 3);
}

TEST_CASE("with drift, a mapped rock appears to have moved by exactly the rover's error") {
    auto m = mission({{"A", {0, 60}, true}});
    add_rock(m, {9, 50}, 3, true);
    m.scenario.faults = {{FaultKind::odometry_drift, 0, {0.06, 0}, true}};
    Episode episode(m);
    episode.act(drive_to({0, 50}), 120, true);
    const auto view = episode.look();
    REQUIRE(view.rocks.size() == 1);
    const double error = distance(view.state.position, episode.truth().position);
    CHECK(error > 2);
    CHECK(distance(view.rocks[0].center, {9, 50}) == doctest::Approx(error).epsilon(0.01));
}

TEST_CASE("a message ends the wait, so a pilot can always react to it") {
    auto m = mission();
    m.updates = {{5, "Come home.", "", {}, 100}};
    Episode episode(m);
    episode.act(drive_to({30, 0}), 60);
    const auto view = episode.look();
    CHECK(view.now_s == doctest::Approx(5));
    REQUIRE(view.messages.size() == 1);
    CHECK(view.messages[0].text == "Come home.");
    CHECK(episode.look().messages.empty()); // Delivered once.
}

TEST_CASE("waiting for a stop works across the signal delay") {
    auto m = mission();
    m.scenario.signal_delay_s = 6;
    Episode episode(m);
    episode.act(drive_to({30, 0}), 120, true);
    const auto view = episode.look();
    CHECK(view.state.mode == Mode::arrived); // Not fooled by the old "idle" still arriving.
    CHECK(view.now_s - view.state.simulation_time_s == doctest::Approx(6).epsilon(0.02));
}

TEST_CASE("a refusal reaches the pilot after the delay") {
    auto m = mission();
    m.scenario.signal_delay_s = 3;
    Episode episode(m);
    episode.act({{CommandType::start}}, 5.5); // No waypoint yet.
    CHECK(episode.look().refusals.empty());
    episode.act({}, 1);
    CHECK(episode.look().refusals.size() == 1);
}

TEST_CASE("a run ends at the time limit, a crash, or a dead battery") {
    auto slow = mission();
    slow.time_limit_s = 12;
    Episode late(slow);
    late.act({}, 1000);
    CHECK(late.over());
    CHECK(late.now_s() == doctest::Approx(12));

    auto rocky = mission();
    add_rock(rocky, {15, 0}, 2, false);
    Episode crash(rocky);
    crash.act(drive_to({30, 0}), 1000);
    CHECK(crash.over());
    CHECK(crash.now_s() < 20);

    auto weak = mission();
    weak.battery_percent = 3;
    Episode dead(weak);
    dead.act(drive_to({30, 0}), 1000);
    CHECK(dead.over());
    CHECK(dead.truth().battery_percent == 0);

    for (const double wait :
         {-1.0, std::numeric_limits<double>::quiet_NaN(), std::numeric_limits<double>::infinity()})
        CHECK_THROWS_AS(Episode(mission()).act({}, wait), std::invalid_argument);
}
