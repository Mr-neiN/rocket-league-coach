// Records each trip off the ground, from just before takeoff to just after landing.
#pragma once
#include <deque>
#include <optional>
#include <vector>

struct FlightTick {
    double t = 0;
    float car[3] = {}, carVel[3] = {};
    float yaw = 0, pitch = 0, roll = 0;   // degrees
    float ball[3] = {}, ballVel[3] = {};
    int wheels = 0;                       // wheels on the arena
    int flags = 0;                        // 1 jumped, 2 double jumped or flipped, 4 flipping now
    float stickForward = 0, stickRight = 0;
    bool boosting = false;
};

class FlightRecorder {
public:
    // Returns the flight once it's over, with t in seconds since takeoff.
    std::optional<std::vector<FlightTick>> feed(const FlightTick& k) {
        std::optional<std::vector<FlightTick>> out;
        const bool changed = k.flags != prev.flags || k.wheels != prev.wheels;
        if (!flying) {
            if (ticks.empty() || changed || k.t - ticks.back().t >= STEP) ticks.push_back(k);
            while (k.t - ticks.front().t > 0.5) ticks.pop_front();
            if (k.wheels == 0 && prev.wheels > 0) {
                flying = true;
                jumped = false;
                takeoff = k.t;
                landedAt = -1;
            }
        } else {
            if (changed || k.t - ticks.back().t >= STEP) ticks.push_back(k);
            if (k.wheels < 3) landedAt = -1;
            else if (landedAt < 0) landedAt = k.t;
            if ((landedAt >= 0 && k.t - landedAt > 0.35) || k.t - takeoff > 4) {
                if (jumped) {
                    out.emplace(ticks.begin(), ticks.end());
                    for (auto& p : *out) p.t -= takeoff;
                }
                flying = false;
                ticks.clear();
            }
        }
        if (flying && k.flags) jumped = true;
        prev = k;
        return out;
    }

private:
    static constexpr double STEP = 0.02;
    std::deque<FlightTick> ticks;
    FlightTick prev;
    bool flying = false, jumped = false;
    double takeoff = 0, landedAt = -1;
};
