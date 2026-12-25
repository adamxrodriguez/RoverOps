#include "roverops/mission.hpp"

#include "roverops/link.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <set>
#include <stdexcept>

namespace roverops {
using nlohmann::json;
namespace {
[[noreturn]] void fail(const std::string& message) {
    throw std::invalid_argument("Mission: " + message);
}
bool within(double value, double low, double high) {
    return std::isfinite(value) && value >= low && value <= high;
}
std::string text(const json& object, const char* key) {
    if (!object.contains(key) || !object.at(key).is_string())
        fail(std::string(key) + " is required and must be text");
    return object.at(key).get<std::string>();
}
bool flag(const json& object, const char* key) {
    if (!object.contains(key) || !object.at(key).is_boolean())
        fail(std::string(key) + " is required and must be true or false");
    return object.at(key).get<bool>();
}

Update parse_update(const json& item) {
    check_keys(item, {"at_s", "text", "effect"});
    Update update;
    update.at_s = number(item, "at_s");
    update.text = text(item, "text");
    if (!item.contains("effect"))
        fail("an update needs an effect, or the grader could not judge it");
    const auto& effect = item.at("effect");
    check_keys(effect, {"forbid", "must", "home_by_s"});
    if (effect.empty())
        fail("an update's effect cannot be empty");
    if (effect.contains("forbid"))
        update.forbid = text(effect, "forbid");
    if (effect.contains("must")) {
        update.must.emplace();
        for (const auto& id : list(effect, "must")) {
            if (!id.is_string())
                fail("must is a list of site ids");
            update.must->push_back(id.get<std::string>());
        }
    }
    if (effect.contains("home_by_s"))
        update.home_by_s = number(effect, "home_by_s");
    return update;
}
} // namespace

DynamicsConfig Mission::dynamics() const {
    DynamicsConfig config;
    config.world_limit_m = world_limit_m;
    config.initial_battery_percent = battery_percent;
    config.motion_drain_percent_per_m = mission_motion_drain_percent_per_m;
    config.idle_drain_percent_per_s = mission_idle_drain_percent_per_s;
    return config;
}

bool Mission::map_complete() const {
    return std::all_of(mapped.begin(), mapped.end(), [](bool known) { return known; });
}

void Mission::validate() const {
    if (id.empty() || id.size() > 64)
        fail("id must be 1 to 64 characters");
    if (tier < 1 || tier > 6)
        fail("tier must be 1 to 6");
    if (!within(world_limit_m, 20, 1000))
        fail("world_limit_m must be 20 to 1000");
    if (!within(battery_percent, 1, 100))
        fail("battery_percent must be 1 to 100");
    if (!within(time_limit_s, 10, 3600))
        fail("time_limit_s must be 10 to 3600");
    dynamics().validate();
    scenario.world.validate();
    for (const auto& fault : scenario.faults)
        fault.validate();
    (void)Link(scenario.signal_delay_s); // Checks the range.
    if (mapped.size() != scenario.world.hazards.size())
        fail("every hazard needs a mapped flag");

    if (sites.empty() || sites.size() > 8)
        fail("a mission has 1 to 8 sites");
    std::set<std::string> ids;
    for (const auto& site : sites) {
        if (site.id.empty() || site.id.size() > 8 || !ids.insert(site.id).second)
            fail("site ids must be unique and 1 to 8 characters");
        if (!within(site.position.x_m, -world_limit_m, world_limit_m) ||
            !within(site.position.y_m, -world_limit_m, world_limit_m))
            fail("site " + site.id + " is outside the world");
        if (distance(site.position, {}) <= 2 * visit_radius_m)
            fail("site " + site.id + " is too close to home to tell a visit from standing still");
        for (const auto& hazard : scenario.world.hazards)
            if (hazard.kind == HazardKind::rock &&
                distance(site.position, hazard.center) <= hazard.radius_m + rover_radius_m)
                fail("site " + site.id + " is inside a rock");
    }
    if (std::none_of(sites.begin(), sites.end(), [](const Site& site) { return site.must; }))
        fail("at least one site must be a must-do");

    double previous = 0;
    for (const auto& update : updates) {
        if (!within(update.at_s, previous, time_limit_s))
            fail("updates must be in time order and inside the time limit");
        previous = update.at_s;
        if (update.text.empty() || update.text.size() > 400)
            fail("update text must be 1 to 400 characters");
        if (!update.forbid.empty() && !ids.contains(update.forbid))
            fail("update forbids an unknown site");
        if (update.must) {
            for (const auto& site : *update.must)
                if (!ids.contains(site) || site == update.forbid)
                    fail("update requires a site that is unknown or off limits");
        }
        if (update.home_by_s && !within(*update.home_by_s, update.at_s, time_limit_s))
            fail("home_by_s must fall between the update and the time limit");
    }
}

Mission parse_mission(const json& input) {
    check_keys(input, {"id", "tier", "world_limit_m", "battery_percent", "time_limit_s",
                       "signal_delay_s", "sites", "hazards", "faults", "updates"});
    for (const auto* key : {"sites", "hazards", "faults", "updates"})
        if (!input.contains(key))
            fail(std::string(key) + " is required, even when empty");
    Mission mission;
    mission.id = text(input, "id");
    if (!input.contains("tier") || !input.at("tier").is_number_integer())
        fail("tier must be a whole number");
    mission.tier = input.at("tier").get<int>();
    mission.world_limit_m = number(input, "world_limit_m");
    mission.battery_percent = number(input, "battery_percent");
    mission.time_limit_s = number(input, "time_limit_s");
    mission.scenario.signal_delay_s = number(input, "signal_delay_s");
    for (const auto& item : list(input, "sites")) {
        check_keys(item, {"id", "x_m", "y_m", "must"});
        mission.sites.push_back(
            {text(item, "id"), {number(item, "x_m"), number(item, "y_m")}, flag(item, "must")});
    }
    for (auto item : list(input, "hazards")) { // A copy, so "mapped" can be taken off it.
        mission.mapped.push_back(flag(item, "mapped"));
        item.erase("mapped");
        mission.scenario.world.hazards.push_back(parse_hazard(item));
    }
    for (const auto& item : list(input, "faults"))
        mission.scenario.faults.push_back(parse_fault(item));
    for (const auto& item : list(input, "updates"))
        mission.updates.push_back(parse_update(item));
    mission.validate();
    return mission;
}

Mission load_mission(const std::filesystem::path& path) {
    std::ifstream file(path);
    if (!file)
        throw std::runtime_error("Cannot open mission: " + path.string());
    return parse_mission(json::parse(file));
}

json effect_json(const Update& update) {
    json effect = json::object();
    if (!update.forbid.empty())
        effect["forbid"] = update.forbid;
    if (update.must)
        effect["must"] = *update.must;
    if (update.home_by_s)
        effect["home_by_s"] = *update.home_by_s;
    return effect;
}

} // namespace roverops
