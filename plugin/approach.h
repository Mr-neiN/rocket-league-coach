// Remembers the last moments of flight, so a ball touch can be judged on how you got there.
#pragma once
#include <deque>
#include <vector>

struct ApproachTick {
    double t = 0;
    float angle = 0;                  // degrees between the car's underside and the ball
    float distance = 0;
    float ballForward = 0, ballRight = 0;  // ball position along the car's own axes
    float closing = 0, carUp = 0, ballUp = 0;  // speeds
};

class Approach {
public:
    void feed(const ApproachTick& k, bool onArena) {
        if (onArena) { ticks.clear(); return; }
        if (!ticks.empty() && k.t - ticks.back().t < 0.024) return;  // about 40 a second
        ticks.push_back(k);
        while (k.t - ticks.front().t > 2.0) ticks.pop_front();
    }
    // The 1.2 s before the touch, with t as seconds relative to it (so negative).
    std::vector<ApproachTick> before(double touchAt) const {
        std::vector<ApproachTick> out;
        for (ApproachTick k : ticks) {
            k.t -= touchAt;
            if (k.t < 0 && k.t > -1.2) out.push_back(k);
        }
        return out;
    }

private:
    std::deque<ApproachTick> ticks;
};
