#include "roverops/wire.hpp"

namespace roverops {
using nlohmann::json;

void check_keys(const json& object, const std::set<std::string>& allowed) {
    if (!object.is_object())
        throw std::invalid_argument("Expected a JSON object");
    for (const auto& [key, value] : object.items()) {
        (void)value;
        if (!allowed.contains(key))
            throw std::invalid_argument("Unknown field: " + key);
    }
}

double number(const json& object, const char* key) {
    if (!object.contains(key) || !object.at(key).is_number())
        throw std::invalid_argument(std::string(key) + " is required and must be a number");
    return object.at(key).get<double>();
}

const json& list(const json& object, const char* key) {
    if (!object.at(key).is_array())
        throw std::invalid_argument(std::string(key) + " must be a list");
    return object.at(key);
}

Hazard parse_hazard(const json& item) {
    check_keys(item, {"kind", "x_m", "y_m", "radius_m"});
    return {kind_of<HazardKind>(item, {{"rock", HazardKind::rock}, {"sand", HazardKind::sand}}),
            {number(item, "x_m"), number(item, "y_m")},
            number(item, "radius_m")};
}

Fault parse_fault(const json& item) {
    Fault fault;
    fault.kind = kind_of<FaultKind>(item, {{"odometry_drift", FaultKind::odometry_drift},
                                           {"battery_stuck", FaultKind::battery_stuck}});
    const bool drifts = fault.kind == FaultKind::odometry_drift;
    check_keys(item, drifts ? std::set<std::string>{"kind", "at_s", "silent", "x_per_m", "y_per_m"}
                            : std::set<std::string>{"kind", "at_s", "silent"});
    fault.at_s = number(item, "at_s");
    fault.silent = item.value("silent", false);
    if (drifts)
        fault.drift_per_m = {number(item, "x_per_m"), number(item, "y_per_m")};
    return fault;
}

Command parse_command(const json& payload) {
    if (!payload.is_object() || !payload.contains("command") || !payload.at("command").is_string())
        throw std::invalid_argument("Body must be an object with a string command field");
    const auto name = payload.at("command").get<std::string>();
    static const std::map<std::string, CommandType> types{
        {"start", CommandType::start},
        {"pause", CommandType::pause},
        {"emergency_stop", CommandType::emergency_stop},
        {"resume", CommandType::resume},
        {"set_velocity", CommandType::set_velocity},
        {"set_waypoint", CommandType::set_waypoint},
        {"return_home", CommandType::return_home},
        {"localize", CommandType::localize}};
    const auto found = types.find(name);
    if (found == types.end())
        throw std::invalid_argument("Unknown command: " + name);
    Command command{found->second};
    if (command.type == CommandType::set_velocity) {
        check_keys(payload, {"command", "velocity_mps"});
        if (!payload.contains("velocity_mps") || !payload.at("velocity_mps").is_number())
            throw std::invalid_argument("set_velocity requires numeric velocity_mps");
        command.velocity_mps = payload.at("velocity_mps").get<double>();
    } else if (command.type == CommandType::set_waypoint) {
        check_keys(payload, {"command", "x_m", "y_m"});
        if (!payload.contains("x_m") || !payload.contains("y_m") ||
            !payload.at("x_m").is_number() || !payload.at("y_m").is_number())
            throw std::invalid_argument("set_waypoint requires numeric x_m and y_m");
        command.waypoint = {payload.at("x_m").get<double>(), payload.at("y_m").get<double>()};
    } else
        check_keys(payload, {"command"});
    return command;
}

} // namespace roverops
