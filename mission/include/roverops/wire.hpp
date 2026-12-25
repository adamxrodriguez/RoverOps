#pragma once

#include "roverops/rover.hpp"
#include <map>
#include <nlohmann/json.hpp>
#include <set>
#include <stdexcept>
#include <string>

// Strict JSON parsing shared by the server and the mission runner. Anything unexpected throws
// std::invalid_argument: a misspelled field should stop the program, not change its meaning.
namespace roverops {

void check_keys(const nlohmann::json& object, const std::set<std::string>& allowed);
double number(const nlohmann::json& object, const char* key);
const nlohmann::json& list(const nlohmann::json& object, const char* key);

template <typename Kind>
Kind kind_of(const nlohmann::json& object, const std::map<std::string, Kind>& kinds) {
    const auto found = kinds.find(object.value("kind", ""));
    if (found == kinds.end())
        throw std::invalid_argument("Unknown or missing kind");
    return found->second;
}

Hazard parse_hazard(const nlohmann::json& item);
Fault parse_fault(const nlohmann::json& item);
Command parse_command(const nlohmann::json& payload);

} // namespace roverops
