// The turn gauge for flicks and the aim marker after a flip reset. No game code, so it can be tested alone.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <optional>
#include <string>

#include "reset_follow.h"

struct Guide {
    enum Kind { Off, Turn, Aim } kind = Off;
    float from = 0, to = 0;   // degrees that count as good, for Turn
    bool noseDown = false;    // measure how far the nose is tipped down (musty) instead of the turn
};

// Reads "guide off", "guide aim" or "guide turn <from> <to> <nose down: 0 or 1>".
inline std::optional<Guide> parseGuide(const std::string& text) {
    Guide g;
    if (text == "guide off") return g;
    if (text == "guide aim") { g.kind = Guide::Aim; return g; }
    int nose = 0;
    if (std::sscanf(text.c_str(), "guide turn %f %f %d", &g.from, &g.to, &nose) != 3) return std::nullopt;
    if (!(g.from >= 0 && g.from < g.to && g.to <= 180)) return std::nullopt;
    g.kind = Guide::Turn;
    g.noseDown = nose != 0;
    return g;
}

constexpr float DEG = 57.29578f;

// The same sums as grade_flick in flights.py. Angles in degrees.
inline float turnedBy(float startYaw, float yaw) { return std::fabs(std::remainder(yaw - startYaw, 360.0f)); }
inline float noseDownBy(float startYaw, float yaw, float pitch) {
    const float level = std::cos(pitch / DEG) * std::cos((yaw - startYaw) / DEG);
    return std::atan2(-std::sin(pitch / DEG), level) * DEG;
}

// Follows one jump: how far you've turned since takeoff, held at the value you flipped at.
class TurnTracker {
public:
    bool showing = false, flipped = false;
    float value = 0;

    void feed(int worldWheels, bool jumped, bool flippedNow, float yaw, float pitch, bool ballNear, bool noseDown) {
        if (worldWheels > 0) {
            showing = flipped = false;
            grounded = true;
            return;
        }
        if (grounded) {
            grounded = false;
            startYaw = yaw;
            carrying = ballNear;
        }
        showing = carrying && (jumped || flippedNow);
        if (flipped) return;
        value = noseDown ? noseDownBy(startYaw, yaw, pitch) : turnedBy(startYaw, yaw);
        flipped = flippedNow;
    }

private:
    bool grounded = false, carrying = false;
    float startYaw = 0;
};

struct AimPoint {
    Vec3 direction;       // where to point the nose, length 1
    float distance = 0;   // how far away the ball will be when you meet it
    float off = 0;        // degrees between the nose and that direction
};

// Seconds to swing the nose round by an angle in radians with full stick. RocketSim's pitch control
// speeds the turn up by 12.46 radians per second, every second.
inline float turnTime(float angle) { return std::sqrt(2 * angle / 12.46f); }

// Where to point and boost to catch a ball that's drifting away. Car and ball fall alike, so gravity
// cancels, as in catch_up in engine.py. Nothing if the ball is staying close enough to flip into.
inline std::optional<AimPoint> aimAfterReset(Vec3 gap, Vec3 drift, Vec3 nose) {
    constexpr float CONTACT = 160, BOOST = 1058, CLOSE = 200;
    auto at = [&](float t) { return Vec3{gap.x + drift.x * t, gap.y + drift.y * t, gap.z + drift.z * t}; };
    auto size = [](Vec3 v) { return std::sqrt(v.x * v.x + v.y * v.y + v.z * v.z); };
    if (size(at(0)) < CLOSE && size(at(0.4f)) < CLOSE) return std::nullopt;
    auto offBy = [&](Vec3 p) {
        const float c = (nose.x * p.x + nose.y * p.y + nose.z * p.z) / std::max(size(p), 1.0f);
        return std::acos(std::clamp(c, -1.0f, 1.0f));
    };
    float t = 0.4f;
    for (; t < 2.0f; t += 0.02f) {
        const float pushing = std::max(0.0f, t - turnTime(offBy(at(t))));
        if (0.5f * BOOST * pushing * pushing >= size(at(t)) - CONTACT) break;
    }
    const Vec3 p = at(t);
    AimPoint a;
    a.distance = size(p);
    if (a.distance < 1) return std::nullopt;
    a.direction = {p.x / a.distance, p.y / a.distance, p.z / a.distance};
    a.off = offBy(p) * DEG;
    return a;
}
