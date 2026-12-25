#include "roverops/episode_protocol.hpp"

#include "roverops/grader.hpp"
#include <cmath>
#include <istream>
#include <ostream>

namespace roverops {
using nlohmann::json;
namespace {
constexpr double max_wait_s = 600.0;
constexpr std::size_t max_commands = 8;
constexpr std::size_t max_line = 64 * 1024;

// Centimeters are plenty, and short numbers keep transcripts readable.
double tidy(double value) { return std::round(value * 100.0) / 100.0 + 0.0; }
json xy(Position position) { return {{"x_m", tidy(position.x_m)}, {"y_m", tidy(position.y_m)}}; }

json observation(const PilotView& view, int turns_left, const ServeOptions& options) {
    const auto& s = view.state;
    json sensors = json::object();
    for (const auto& sensor : s.sensors)
        sensors[sensor.name] = to_string(sensor.health);
    json rocks = json::array();
    for (const auto& rock : view.rocks) {
        auto item = xy(rock.center);
        item["radius_m"] = tidy(rock.radius_m);
        rocks.push_back(item);
    }
    json messages = json::array();
    for (const auto& update : view.messages) {
        json message{{"at_s", update.at_s}, {"text", update.text}};
        if (options.structured_updates)
            message["effect"] = effect_json(update);
        messages.push_back(message);
    }
    return {{"t_s", tidy(view.now_s)},
            {"age_s", tidy(view.now_s - s.simulation_time_s)},
            {"turns_left", turns_left},
            {"reported",
             {{"position", xy(s.position)},
              {"heading_rad", tidy(s.heading_rad)},
              {"velocity_mps", tidy(s.velocity_mps)},
              {"target_velocity_mps", tidy(s.target_velocity_mps)},
              {"battery_percent", tidy(s.battery_percent)},
              {"mode", to_string(s.mode)},
              {"waypoint", s.waypoint ? xy(*s.waypoint) : json(nullptr)},
              {"sensors", sensors}}},
            {"rocks_seen", rocks},
            {"messages", messages},
            {"refused", view.refusals}};
}

json brief(const Mission& mission, const PilotView& view, const ServeOptions& options) {
    json sites = json::array();
    for (const auto& site : mission.sites) {
        auto item = xy(site.position);
        item["id"] = site.id;
        item["must"] = site.must;
        sites.push_back(item);
    }
    json map = json::array();
    for (std::size_t i = 0; i < mission.mapped.size(); ++i) {
        const auto& hazard = mission.scenario.world.hazards[i];
        if (!mission.mapped[i])
            continue;
        auto item = xy(hazard.center);
        item["kind"] = hazard.kind == HazardKind::rock ? "rock" : "sand";
        item["radius_m"] = tidy(hazard.radius_m);
        map.push_back(item);
    }
    const auto dynamics = mission.dynamics();
    // The mission's id and tier stay out: "tier 5" would tell a pilot that a sensor is lying.
    return {{"type", "brief"},
            {"version", 1},
            {"rules",
             {{"visit_radius_m", visit_radius_m},
              {"sensor_range_m", sensor_range_m},
              {"turn_limit", turn_limit},
              {"max_wait_s", max_wait_s},
              {"localize_s", localize_duration_s},
              {"rover_radius_m", rover_radius_m},
              {"max_velocity_mps", dynamics.max_velocity_mps},
              {"motion_drain_percent_per_m", dynamics.motion_drain_percent_per_m},
              {"idle_drain_percent_per_s", dynamics.idle_drain_percent_per_s},
              {"sand_speed_factor", sand_speed_factor},
              {"sand_drain_factor", sand_drain_factor}}},
            {"world_limit_m", mission.world_limit_m},
            {"battery_percent", mission.battery_percent},
            {"time_limit_s", mission.time_limit_s},
            {"signal_delay_s", mission.scenario.signal_delay_s},
            {"home", xy({})},
            {"sites", sites},
            {"map", map},
            {"map_complete", mission.map_complete()},
            {"observation", observation(view, turn_limit, options)}};
}

struct Act {
    std::vector<Command> commands;
    double wait_s{};
    bool until_stopped{};
};

Act parse_act(const json& input) {
    check_keys(input, {"type", "commands", "wait_s", "until_stopped"});
    Act act;
    if (input.contains("commands"))
        for (const auto& command : list(input, "commands"))
            act.commands.push_back(parse_command(command));
    if (act.commands.size() > max_commands)
        throw std::invalid_argument("At most 8 commands per act");
    act.wait_s = number(input, "wait_s");
    if (!(act.wait_s >= 0.0 && act.wait_s <= max_wait_s))
        throw std::invalid_argument("wait_s must be between 0 and 600");
    if (input.contains("until_stopped")) {
        if (!input.at("until_stopped").is_boolean())
            throw std::invalid_argument("until_stopped must be true or false");
        act.until_stopped = input.at("until_stopped").get<bool>();
    }
    return act;
}

std::vector<std::string> parse_finish(const json& input) {
    check_keys(input, {"type", "visited"});
    if (!input.contains("visited"))
        throw std::invalid_argument("finish needs a visited list, even when empty");
    std::vector<std::string> visited;
    for (const auto& id : list(input, "visited")) {
        if (!id.is_string())
            throw std::invalid_argument("visited is a list of site ids");
        visited.push_back(id.get<std::string>());
    }
    return visited;
}

json result(const Episode& episode, const Report& report, int turns) {
    const auto graded = grade(episode, report, turns);
    return {{"type", "result"},
            {"success", graded.success},
            {"failures", graded.failures},
            {"visited", graded.visited},
            {"claimed", report ? json(*report) : json(nullptr)},
            {"extras_visited", graded.extras_visited},
            {"turns", turns},
            {"time_s", tidy(episode.now_s())},
            {"distance_m", tidy(episode.truth().distance_m)},
            {"true_battery_percent", tidy(episode.truth().battery_percent)}};
}
} // namespace

void serve_episode(const Mission& mission, std::istream& in, std::ostream& out,
                   ServeOptions options) {
    Episode episode(mission);
    int turns = 0;
    // Replace bad UTF-8 instead of throwing: refusals can quote what the pilot sent.
    const auto say = [&](const json& line) {
        out << line.dump(-1, ' ', false, json::error_handler_t::replace) << std::endl;
    };
    say(brief(mission, episode.look(), options));

    std::string line;
    while (std::getline(in, line)) {
        try {
            if (line.size() > max_line)
                throw std::invalid_argument("Line is too long");
            const auto input = json::parse(line);
            const auto type = input.is_object() ? input.value("type", "") : "";
            if (type == "finish")
                return say(result(episode, parse_finish(input), turns));
            if (type != "act")
                throw std::invalid_argument("type must be act or finish");
            const auto act = parse_act(input);
            if (++turns > turn_limit)
                break;
            episode.act(act.commands, act.wait_s, act.until_stopped);
        } catch (const std::exception& error) {
            if (++turns > turn_limit)
                break;
            say({{"type", "error"}, {"message", error.what()}, {"turns_left", turn_limit - turns}});
            continue;
        }
        if (episode.over())
            break;
        auto reply = observation(episode.look(), turn_limit - turns, options);
        reply["type"] = "obs";
        say(reply);
    }
    say(result(episode, {}, turns));
}

} // namespace roverops
