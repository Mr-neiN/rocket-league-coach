// The green ring that shows where the ball's own ground ring should be before a flick.
#pragma once
#include <array>
#include <cmath>
#include <cstdio>
#include <optional>
#include <string>
#include <vector>

struct RingTarget {
    float ahead = 0;                 // cm in front of the car's centre
    float nearest = 0, farthest = 0; // how far ahead still counts as good
    float side = 0;                  // how far to either side still counts as good

    // Is the ball in the right place? Both numbers are relative to the car.
    bool good(float ballAhead, float ballRight) const {
        return ballAhead >= nearest && ballAhead <= farthest && std::fabs(ballRight) <= side;
    }
};

// Reads "ring <ahead> <nearest> <farthest> <side>" from the coach. Anything else means no ring.
inline std::optional<RingTarget> parseRing(const std::string& text) {
    RingTarget r;
    char extra;
    if (std::sscanf(text.c_str(), "ring %f %f %f %f %c", &r.ahead, &r.nearest, &r.farthest, &r.side, &extra) != 4)
        return std::nullopt;
    for (float v : {r.ahead, r.nearest, r.farthest, r.side})
        if (!std::isfinite(v) || std::fabs(v) > 500) return std::nullopt;
    return r;
}

// Reads "list <line>\n<line>..." from the coach: what a good shot needs. Empty means show nothing.
inline std::optional<std::vector<std::string>> parseList(const std::string& text) {
    if (text.rfind("list ", 0) != 0) return std::nullopt;
    std::vector<std::string> lines;
    std::string line;
    for (char c : text.substr(5) + "\n") {
        if (c != '\n') line += c;
        else {
            if (!line.empty() && lines.size() < 8) lines.push_back(line);
            line.clear();
        }
    }
    return lines;
}

constexpr int RING_POINTS = 48;

// Points of the ring as x, y in the arena. yaw is where the car's nose points, in radians.
inline std::array<std::array<float, 2>, RING_POINTS> ringPoints(float carX, float carY, float yaw, float ahead,
                                                                float radius) {
    std::array<std::array<float, 2>, RING_POINTS> out;
    const float x = carX + ahead * std::cos(yaw), y = carY + ahead * std::sin(yaw);
    for (int i = 0; i < RING_POINTS; ++i) {
        const float a = 6.2831853f * i / RING_POINTS;
        out[i] = {x + radius * std::cos(a), y + radius * std::sin(a)};
    }
    return out;
}
