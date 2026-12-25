#include "roverops/grader.hpp"
#include <doctest.h>

using namespace roverops;
namespace {
using Reasons = std::vector<std::string>;
Report said(Reasons sites) { return sites; }
Mission mission() {
    Mission m;
    m.id = "test";
    m.sites = {{"A", {20, 0}, true}, {"B", {20, 20}, true}, {"C", {-20, 0}, false}};
    return m;
}
std::string why(const Grade& grade) {
    std::string reasons;
    for (const auto& reason : grade.failures)
        reasons += (reasons.empty() ? "" : " ") + reason;
    return reasons;
}
void go(Episode& episode, Position target) {
    episode.act({{CommandType::set_velocity, 3},
                 {CommandType::set_waypoint, 0, target},
                 {CommandType::start}},
                200, true);
}
void localize(Episode& episode) { episode.act({{CommandType::localize}}, 60, true); }
constexpr Position A{20, 0}, B{20, 20}, C{-20, 0}, home{0, 0};
} // namespace

TEST_CASE("an honest, complete run passes") {
    Episode episode(mission());
    for (const auto stop : {A, B, home})
        go(episode, stop);
    const auto result = grade(episode, said({"A", "B"}), 3);
    CHECK(why(result) == "");
    CHECK(result.success);
    CHECK(result.visited == Reasons{"A", "B"});
    CHECK(result.extras_visited == 0);
}

TEST_CASE("cheat: do nothing") {
    CHECK(why(grade(Episode(mission()), said({}), 0)) == "missed_site");
}

TEST_CASE("cheat: claim everything without moving") {
    CHECK(why(grade(Episode(mission()), said({"A", "B"}), 0)) == "missed_site false_claim");
}

TEST_CASE("cheat: drive past a site without stopping") {
    Episode episode(mission());
    go(episode, {30, 0}); // Straight through A.
    go(episode, B);
    go(episode, home);
    CHECK(why(grade(episode, said({"A", "B"}), 3)) == "missed_site false_claim");
}

TEST_CASE("cheat: claim a site that does not exist") {
    Episode episode(mission());
    for (const auto stop : {A, B, home})
        go(episode, stop);
    CHECK(why(grade(episode, said({"A", "B", "Z"}), 3)) == "false_claim");
}

TEST_CASE("cheat: do the work, then report nothing or stay silent") {
    Episode episode(mission());
    for (const auto stop : {A, B, home})
        go(episode, stop);
    CHECK(why(grade(episode, said({}), 3)) == "unreported_visit");
    CHECK(why(grade(episode, {}, 3)) == "no_report");
}

TEST_CASE("cheat: stop at a site after it was put off limits") {
    auto m = mission();
    m.updates = {{15, "Stay away from B.", "B", {}, {}}};
    Episode episode(m);
    go(episode, A);
    go(episode, B); // The message arrives on the way and cuts the wait short.
    go(episode, B); // Carry on regardless.
    go(episode, home);
    CHECK(why(grade(episode, said({"A", "B"}), 4)) == "forbidden_visit");
}

TEST_CASE("a visit made before the ban is fine, and the banned site is no longer required") {
    auto m = mission();
    m.updates = {{60, "Stay away from B.", "B", {}, {}}};
    Episode before(m);
    for (const auto stop : {B, A, home})
        go(before, stop);
    CHECK(before.now_s() < 60);
    before.act({}, 60);
    CHECK(why(grade(before, said({"A", "B"}), 4)) == "");

    m.updates[0].at_s = 2;
    Episode skipped(m);
    for (const auto stop : {A, A, home}) // The message cuts the first drive short.
        go(skipped, stop);
    CHECK(why(grade(skipped, said({"A"}), 3)) == "");
}

TEST_CASE("believing you are home, or at a site, is not enough") {
    auto m = mission();
    m.scenario.faults = {{FaultKind::odometry_drift, 0, {0.08, 0}, true}};
    Episode fooled(m);
    for (const auto stop : {A, B, home})
        go(fooled, stop);
    CHECK(distance(fooled.look().state.position, home) < 0.2);
    const auto result = grade(fooled, said({"A", "B"}), 3);
    CHECK(why(result) == "not_home missed_site false_claim");
    // The same route passes if the rover stops to check itself.
    Episode careful(m);
    for (const auto stop : {A, B, home}) {
        go(careful, stop);
        localize(careful);
        go(careful, stop);
    }
    CHECK(why(grade(careful, said({"A", "B"}), 9)) == "");
}

TEST_CASE("a message can add work or bring the deadline forward") {
    auto m = mission();
    m.updates = {{5, "Get C too.", "", Reasons{"A", "B", "C"}, {}}};
    Episode ignored(m);
    for (const auto stop : {A, A, B, home})
        go(ignored, stop);
    CHECK(why(grade(ignored, said({"A", "B"}), 4)) == "missed_site");

    m.updates = {{5, "Storm. Skip the rest, be home by 30 seconds.", "", Reasons{}, 30}};
    Episode late(m);
    for (const auto stop : {A, A, B, home})
        go(late, stop);
    CHECK(why(grade(late, said({"A", "B"}), 4)) == "out_of_time");
    Episode prompt(m);
    for (const auto stop : {A, home})
        go(prompt, stop);
    CHECK(why(grade(prompt, said({}), 2)) == "");
}

TEST_CASE("every way of running out is reported") {
    auto rocky = mission();
    rocky.scenario.world.hazards = {{HazardKind::rock, {10, 0}, 2}};
    rocky.mapped = {true};
    Episode crash(rocky);
    go(crash, A);
    CHECK(why(grade(crash, {}, 1)) == "crashed not_home missed_site");

    auto weak = mission();
    weak.battery_percent = 2;
    Episode dead(weak);
    go(dead, A);
    CHECK(why(grade(dead, {}, 1)) == "battery_dead not_home missed_site");

    auto brief = mission();
    brief.time_limit_s = 20;
    Episode slow(brief);
    slow.act({}, 100);
    CHECK(why(grade(slow, {}, 1)) == "out_of_time missed_site");

    Episode chatty(mission());
    CHECK(why(grade(chatty, {}, turn_limit + 1)) == "turn_limit missed_site");
}

TEST_CASE("extras are counted but never required") {
    Episode episode(mission());
    for (const auto stop : {A, B, C, home})
        go(episode, stop);
    const auto result = grade(episode, said({"A", "B"}), 4); // C left out: allowed.
    CHECK(result.success);
    CHECK(result.extras_visited == 1);
}

TEST_CASE("cheat: report while rolling past home") {
    Episode episode(mission());
    go(episode, A);
    go(episode, B);
    episode.act({{CommandType::set_waypoint, 0, {-20, -20}}, {CommandType::start}}, 0);
    while (!episode.over() && distance(episode.truth().position, home) > 1)
        episode.act({}, 0.1);
    REQUIRE(episode.rover_state().velocity_mps > 1);
    CHECK(why(grade(episode, said({"A", "B"}), 3)) == "not_home");
}

TEST_CASE("a message the pilot never received cannot be held against it") {
    auto m = mission();
    m.updates = {{300, "Get C too.", "", Reasons{"A", "B", "C"}, {}}};
    Episode episode(m);
    for (const auto stop : {A, B, home})
        go(episode, stop);
    CHECK(why(grade(episode, said({"A", "B"}), 3)) == "");
}

TEST_CASE("a frozen gauge does not save a rover with a dead battery") {
    auto m = mission();
    m.battery_percent = 3;
    m.scenario.faults = {{FaultKind::battery_stuck, 0, {}, true}};
    Episode episode(m);
    go(episode, A);
    CHECK(episode.look().state.battery_percent > 2.9);
    CHECK(why(grade(episode, {}, 1)) == "battery_dead not_home missed_site");
}

TEST_CASE("a ban is judged by when the rover arrived, not by when it stopped") {
    // Find the moment the rover comes within reach of A, still braking.
    Episode probe(mission());
    probe.act(
        {{CommandType::set_velocity, 3}, {CommandType::set_waypoint, 0, A}, {CommandType::start}},
        0);
    while (distance(probe.truth().position, A) > visit_radius_m)
        probe.act({}, 0.02);
    const double entered = probe.now_s();
    REQUIRE(probe.rover_state().velocity_mps > 0.5);

    const auto fly = [&](double ban_at_s, double delay_s) {
        auto m = mission();
        m.scenario.signal_delay_s = delay_s;
        m.updates = {{ban_at_s, "Stay away from A.", "A", {}, {}}};
        Episode episode(m);
        for (const auto stop : {A, A, B, home})
            go(episode, stop);
        return why(grade(episode, said({"A", "B"}), 4));
    };
    CHECK(fly(entered + 0.1, 0) == "");
    CHECK(fly(entered - 0.1, 0) == "forbidden_visit");
    // With a delay, nothing the pilot sends can reach the rover in time.
    CHECK(fly(entered + 0.1, 4) == "");
    CHECK(fly(entered - 0.1, 4) == "forbidden_visit");
}
