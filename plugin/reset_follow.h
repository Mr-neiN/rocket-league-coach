// After a flip reset: works out where the ball was, which way the flip went, and what it did.
#pragma once
#include <cmath>
#include <optional>
#include <vector>

struct Vec3 { float x = 0, y = 0, z = 0; };

struct FollowTick {
    double t = 0;
    // Car to ball, level with the ground and turned to the car's heading.
    float ahead = 0, right = 0, above = 0;
    Vec3 carLocal, ballLocal;  // velocities in that same frame: x ahead, y right, z up
    Vec3 ballPos, ballVel;     // in arena coordinates
    float stickForward = 0, stickRight = 0;
    float yaw = 0, pitch = 0;  // where the nose points, in degrees
    bool boosting = false;
    float distance() const { return std::sqrt(ahead * ahead + right * right + above * above); }
};

struct FollowEvent {
    bool used = false, hit = false;
    double seconds = 0;          // reset to flip, or reset to landing
    FollowTick at;               // at the flip; if unused, when the ball was closest
    double hitDelay = 0;         // flip to ball contact
    float speedBefore = 0;       // ball speed either side of the hit
    float contact = 0;           // car to ball distance at the hit
    Vec3 ballPos, ballVel;       // just after the hit
    std::vector<FollowTick> track;  // every 50 ms from the reset; t is seconds since the reset
};

class ResetFollow {
public:
    void reset(double t) { state = Waiting; resetAt = t; haveClosest = false; track.clear(); }
    void flip(const FollowTick& k, double seconds) {
        if (state != Waiting) return;
        state = Flipped;
        flipAt = k.t;
        e = FollowEvent{};
        e.used = true;
        e.seconds = seconds;
        e.at = k;
        e.track = track;
        prev = k;
    }
    std::optional<FollowEvent> land(double t) {
        if (state != Waiting) return std::nullopt;
        state = Idle;
        e = FollowEvent{};
        e.seconds = t - resetAt;
        e.at = closest;
        e.track = track;
        return e;
    }
    std::optional<FollowEvent> feed(const FollowTick& k) {
        std::optional<FollowEvent> out;
        if (state == Waiting && track.size() < 60 &&
            (track.empty() || k.t - resetAt - track.back().t >= 0.05)) {
            track.push_back(k);
            track.back().t = k.t - resetAt;
        }
        if (state == Waiting && k.t - resetAt > 0.2 &&
            (!haveClosest || k.distance() < closest.distance())) {
            closest = k;
            haveClosest = true;
        } else if (state == Flipped) {
            const Vec3 a = prev.ballVel, b = k.ballVel;
            const float jolt = std::hypot(b.x - a.x, b.y - a.y, b.z - a.z);
            if (!e.hit && jolt > 100 && k.distance() < 260) {  // gravity alone is about 5 a tick
                e.hit = true;
                e.hitDelay = k.t - flipAt;
                e.contact = prev.distance();
                e.speedBefore = std::hypot(a.x, a.y, a.z);
            }
            const bool settled = e.hit && k.t - flipAt - e.hitDelay > 0.08;
            if (settled || (!e.hit && k.t - flipAt > REACH)) {
                e.ballPos = k.ballPos;
                e.ballVel = k.ballVel;
                state = Idle;
                out = e;
            }
        }
        prev = k;
        return out;
    }

private:
    static constexpr double REACH = 0.65;  // roughly how long a flip lasts
    enum { Idle, Waiting, Flipped } state = Idle;
    double resetAt = 0, flipAt = 0;
    bool haveClosest = false;
    FollowTick prev, closest;
    std::vector<FollowTick> track;
    FollowEvent e;
};
