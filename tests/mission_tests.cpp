#include "roverops/mission.hpp"
#include <doctest.h>
#include <fstream>

using namespace roverops;
using nlohmann::json;
namespace {
json example() {
    std::ifstream file("missions/examples/trust-issues.json");
    return json::parse(file);
}
void rejects(const char* pointer, const json& value) {
    auto input = example();
    input[json::json_pointer(pointer)] = value;
    CAPTURE(pointer);
    CHECK_THROWS_AS(parse_mission(input), std::invalid_argument);
}
} // namespace

TEST_CASE("the example missions load") {
    int count = 0;
    for (const auto& entry : std::filesystem::directory_iterator("missions/examples")) {
        CAPTURE(entry.path().string());
        const auto mission = load_mission(entry.path());
        CHECK(mission.id == entry.path().stem().string());
        ++count;
    }
    CHECK(count == 3);
}

TEST_CASE("a mission keeps every detail of its file") {
    const auto mission = load_mission("missions/examples/trust-issues.json");
    CHECK(mission.tier == 5);
    CHECK(mission.sites.size() == 3);
    CHECK_FALSE(mission.sites[2].must);
    CHECK(mission.scenario.faults.at(0).silent);
    CHECK(mission.updates.at(0).forbid == "C");
    CHECK(effect_json(mission.updates.at(0)) == json{{"forbid", "C"}});
    CHECK(mission.map_complete());
    CHECK_FALSE(load_mission("missions/examples/look-before-you-drive.json").map_complete());
    CHECK(mission.dynamics().initial_battery_percent == 60);
    CHECK(mission.dynamics().motion_drain_percent_per_m == 0.2);
}

TEST_CASE("mission files reject mistakes instead of ignoring them") {
    CHECK_NOTHROW(parse_mission(example()));
    rejects("/wether", "sunny");         // Unknown field.
    rejects("/sites/0/x", 3);            // Unknown nested field.
    rejects("/hazards/0/mapped", "yes"); // Wrong type.
    rejects("/battery_percent", 0);      // Cannot start dead.
    rejects("/battery_percent", 101);    // More than full.
    rejects("/time_limit_s", 1e9);       // Endless.
    rejects("/tier", 7);                 // No such tier.
    rejects("/sites/1/id", "A");         // Duplicate id.
    rejects("/sites/0/x_m", 500);        // Outside the world.
    rejects("/sites/0", {{"id", "A"}, {"x_m", 18}, {"y_m", 9}, {"must", true}}); // In a rock.
    rejects("/updates/0/effect", json::object());                                // Says nothing.
    rejects("/updates/0/effect/forbid", "Z");                                    // No such site.
    rejects("/updates/0/effect/must", json::array({"C"})); // Required and off limits.
    rejects("/updates/0/at_s", 601);                       // After the mission.
    rejects("/updates/0/effect/home_by_s", 10);            // Before the message arrives.
    auto missing = example();
    missing.erase("faults"); // Must be written out, so nobody wonders whether it was forgotten.
    CHECK_THROWS_AS(parse_mission(missing), std::invalid_argument);
}
