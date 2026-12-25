#include "roverops/episode_protocol.hpp"

#include <exception>
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    try {
        std::string mission;
        roverops::ServeOptions options;
        for (int i = 1; i < argc; ++i) {
            const std::string argument = argv[i];
            if (argument == "--mission" && i + 1 < argc)
                mission = argv[++i];
            else if (argument == "--structured-updates")
                options.structured_updates = true;
            else
                throw std::invalid_argument("Unknown argument: " + argument);
        }
        if (mission.empty())
            throw std::invalid_argument(
                "Usage: roverops_episode --mission file.json [--structured-updates]");
        roverops::serve_episode(roverops::load_mission(mission), std::cin, std::cout, options);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
