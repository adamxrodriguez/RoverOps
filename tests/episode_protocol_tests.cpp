#include "roverops/episode_protocol.hpp"
#include "roverops/grader.hpp"
#include <doctest.h>
#include <fstream>
#include <sstream>

using namespace roverops;
using nlohmann::json;
namespace {
std::string serve(const std::string& mission, const std::string& input, ServeOptions options = {}) {
    std::istringstream in(input);
    std::ostringstream out;
    serve_episode(load_mission("missions/examples/" + mission + ".json"), in, out, options);
    return out.str();
}
std::vector<json> lines(const std::string& text) {
    std::vector<json> parsed;
    std::istringstream in(text);
    for (std::string line; std::getline(in, line);)
        parsed.push_back(json::parse(line));
    return parsed;
}
std::string read(const std::string& path) {
    std::ifstream file(path);
    return {std::istreambuf_iterator<char>(file), {}};
}
std::string drive(double x, double y) {
    return json{{"type", "act"},
                {"commands",
                 {{{"command", "set_velocity"}, {"velocity_mps", 3}},
                  {{"command", "set_waypoint"}, {"x_m", x}, {"y_m", y}},
                  {{"command", "start"}}}},
                {"wait_s", 120},
                {"until_stopped", true}}
               .dump() +
           "\n";
}
} // namespace

TEST_CASE("a recorded transcript replays byte for byte") {
    const auto input = read("tests/transcripts/around-the-rock.in.jsonl");
    const auto expected = read("tests/transcripts/around-the-rock.out.jsonl");
    REQUIRE_FALSE(input.empty());
    CHECK(serve("around-the-rock", input) == expected);
    CHECK(lines(expected).back().at("success") == true);
}

TEST_CASE("the pilot is never told what it should have to find out") {
    // Hidden rocks: nothing about them until one is in range.
    const auto hidden = lines(serve("look-before-you-drive", drive(4, 0) + drive(9, 2)));
    CHECK(hidden[0].at("map").size() == 1);
    CHECK(hidden[0].at("map_complete") == false);
    CHECK(hidden[0].at("observation").at("rocks_seen").dump().find("18.0") == std::string::npos);
    // Faults, future messages, the mission's name and its tier.
    const auto text = serve("trust-issues", drive(8, 0));
    // Everything but the last line, which is the result and comes too late to help.
    const auto before_result = text.substr(0, text.rfind('\n', text.size() - 2));
    for (const auto* secret : {"trust", "tier", "drift", "silent", "fault", "degraded", "landslide",
                               "effect", "truth", "true_"})
        CHECK(before_result.find(secret) == std::string::npos);
}

TEST_CASE("messages arrive as text, and as data only when asked for") {
    const auto wait = json{{"type", "act"}, {"wait_s", 60}}.dump() + "\n";
    const auto plain = lines(serve("trust-issues", wait)).at(1).at("messages").at(0);
    CHECK(plain.at("text").get<std::string>().find("landslide") != std::string::npos);
    CHECK_FALSE(plain.contains("effect"));
    const auto structured = lines(serve("trust-issues", wait, {true})).at(1).at("messages").at(0);
    CHECK(structured.at("effect") == json{{"forbid", "C"}});
}

TEST_CASE("nonsense gets an error, costs a turn, and never ends the program") {
    const std::vector<std::string> nonsense{
        "",
        "hello",
        "[]",
        R"({"type":"dance"})",
        R"({"type":"act"})",
        R"({"type":"act","wait_s":-1})",
        R"({"type":"act","wait_s":601})",
        R"({"type":"act","wait_s":NaN})",
        R"({"type":"act","wait_s":1e999})",
        R"({"type":"act","wait_s":1,"until_stopped":"yes"})",
        R"({"type":"act","wait_s":1,"commands":[{"command":"fly"}]})",
        R"({"type":"act","wait_s":1,"commands":{}})",
        R"({"type":7})",
        R"({"type":"finish"})",
        R"({"type":"finish","visited":[1]})",
        std::string(70000, 'x'),
    };
    std::string input;
    for (const auto& line : nonsense)
        input += line + "\n";
    const auto output =
        lines(serve("around-the-rock", input + R"({"type":"finish","visited":[]})"));
    REQUIRE(output.size() == nonsense.size() + 2);
    for (std::size_t i = 1; i <= nonsense.size(); ++i) {
        CAPTURE(nonsense[i - 1].substr(0, 60));
        CHECK(output[i].at("type") == "error");
        CHECK(output[i].at("turns_left") == turn_limit - static_cast<int>(i));
    }
    CHECK(output.back().at("turns") == static_cast<int>(nonsense.size()));
}

TEST_CASE("the last line is always one result") {
    const auto only_result_last = [](const std::string& text) {
        const auto output = lines(text);
        for (std::size_t i = 0; i + 1 < output.size(); ++i)
            CHECK(output[i].at("type") != "result");
        CHECK(output.back().at("type") == "result");
        return output.back();
    };
    // The pilot hangs up.
    CHECK(only_result_last(serve("around-the-rock", "")).at("failures").dump().find("no_report") !=
          std::string::npos);
    // It crashes, and keeps talking.
    CHECK(only_result_last(serve("around-the-rock", drive(24, 0) + drive(0, 0)))
              .at("failures")
              .at(0) == "crashed");
    // It finishes twice.
    const std::string finish = R"({"type":"finish","visited":[]})"
                               "\n";
    CHECK(only_result_last(serve("around-the-rock", finish + finish)).at("turns") == 0);
    // It never stops talking.
    std::string chatter;
    for (int i = 0; i < 200; ++i)
        chatter += R"({"type":"act","wait_s":0})"
                   "\n";
    CHECK(only_result_last(serve("around-the-rock", chatter)).at("failures").at(0) == "turn_limit");
}
