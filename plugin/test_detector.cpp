#include "approach.h"
#include "flight.h"
#include "reset_detector.h"
#include "reset_follow.h"
#include <cstdio>
#include <functional>
#include <vector>

static int failures = 0;
#define CHECK(x) do { if (!(x)) { std::printf("FAILED line %d: %s\n", __LINE__, #x); ++failures; } } while (0)

// Runs 120 ticks a second; the callback fills in the state for each time.
static std::vector<FlipEvent> run(double seconds, std::function<void(Tick&)> state) {
    ResetDetector d;
    std::vector<FlipEvent> out;
    for (int i = 0; i < seconds * 120; ++i) {
        Tick k;
        k.t = i / 120.0;
        state(k);
        if (auto e = d.feed(k)) out.push_back(*e);
    }
    return out;
}

// On the ground until 0.5, jump, double jump at 0.8, ball contact 2.0 to 2.05.
static void flight(Tick& k, int wheels, bool reset, double flipAt, double landAt = 3.5) {
    const bool air = k.t >= 0.5 && k.t < landAt;
    k.worldWheels = air ? 0 : 4;
    k.onGround = !air;
    k.ballDistance = 1000; k.angle = 10; k.closingSpeed = 300;
    k.jumped = air; k.doubleJumped = air && k.t >= 0.8;
    if (k.t >= 2.0 && k.t < 2.05) { k.ballWheels = wheels; k.ballDistance = 130; }
    if (reset && air && k.t >= 2.01) { k.jumped = false; k.doubleJumped = k.t >= flipAt; }
}

static FollowTick ballAt(double t, float ahead, Vec3 vel) {
    FollowTick k;
    k.t = t; k.ahead = ahead; k.ballVel = vel; k.stickForward = 1;
    return k;
}

static void followTests() {
    ResetFollow f;
    std::optional<FollowEvent> e;
    f.reset(0);
    for (int i = 0; i < 60; ++i) CHECK(!f.feed(ballAt(i / 120.0, 200, {0, 500, 0})));
    f.flip(ballAt(0.5, 200, {0, 500, 0}), 0.5);
    for (int i = 61; i < 200 && !e; ++i) e = f.feed(ballAt(i / 120.0, 170, {0, i < 75 ? 500.f : 2000.f, 0}));
    CHECK(e && e->used && e->hit && e->speedBefore == 500 && e->ballVel.y == 2000);
    CHECK(e && e->hitDelay > 0.1 && e->hitDelay < 0.15);

    e.reset();
    f.reset(0);
    f.flip(ballAt(0.5, 600, {0, 500, 0}), 0.5);
    for (int i = 61; i < 200 && !e; ++i) e = f.feed(ballAt(i / 120.0, 600, {0, 500, 0}));
    CHECK(e && e->used && !e->hit);

    f.reset(0);                                                      // landed; ball closest at 0.5 s
    for (int i = 0; i < 120; ++i) f.feed(ballAt(i / 120.0, 200 + std::abs(i - 60) * 5.f, {}));
    e = f.land(1.0);
    CHECK(e && !e->used && e->at.ahead == 200 && e->seconds == 1.0);
    CHECK(e && e->track.size() >= 15 && e->track.size() <= 21 && e->track.back().t < 1.0);
    CHECK(!f.land(1.1));
}

static void approachTests() {
    Approach a;
    for (int i = 0; i < 360; ++i) {
        ApproachTick k;
        k.t = i / 120.0;
        a.feed(k, i < 60);   // on the arena until 0.5 s
    }
    const auto all = a.before(2.8);
    CHECK(all.size() > 40 && all.size() < 50);
    CHECK(all.front().t > -1.2 && all.back().t < 0 && all.back().t > -0.03);
    a.feed(ApproachTick{}, true);
    CHECK(a.before(2.8).empty());
}

static void flightTests() {
    FlightRecorder r;
    int flights = 0;
    std::vector<FlightTick> last;
    for (int i = 0; i < 600; ++i) {                 // drive off a ledge at 1 s, jump at 3 s
        FlightTick k;
        k.t = i / 120.0;
        const bool fall = k.t >= 1 && k.t < 1.4, jump = k.t >= 3 && k.t < 4;
        k.wheels = fall || jump ? 0 : 4;
        k.flags = !jump ? 0 : k.t >= 3.5 ? 7 : 1;
        if (auto f = r.feed(k)) { ++flights; last = *f; }
    }
    CHECK(flights == 1);                            // the fall had no jump in it
    CHECK(last.front().t > -0.55 && last.front().t < -0.4 && last.back().t > 1.3 && last.back().t < 1.4);
    bool exact = false;
    for (auto& p : last) exact |= p.flags == 7 && p.t > 0.49 && p.t < 0.51;
    CHECK(exact && last.size() < 130);
}

int main() {
    flightTests();
    approachTests();
    followTests();
    auto e = run(4, [](Tick& k) { flight(k, 4, true, 2.4); });
    CHECK(e.size() == 2);
    CHECK(e[0].kind == FlipEvent::Touch && e[0].got && e[0].wheels == 4 && e[0].angle == 10);
    CHECK(e[0].touchAt > 1.99 && e[0].touchAt < 2.02);
    CHECK(e[1].kind == FlipEvent::Used && e[1].seconds > 0.35 && e[1].seconds < 0.42);

    e = run(4, [](Tick& k) { flight(k, 4, true, 2.06); });           // flip right after contact
    CHECK(e.size() == 2 && e[0].got && e[1].kind == FlipEvent::Used && e[1].seconds < 0.08);

    e = run(4, [](Tick& k) { flight(k, 2, false, 9); });             // only two wheels
    CHECK(e.size() == 1 && !e[0].got && e[0].wheels == 2);

    e = run(4, [](Tick& k) { flight(k, 1, false, 9); });             // a graze
    CHECK(e.empty());

    e = run(4, [](Tick& k) { flight(k, 4, true, 9); });              // never used
    CHECK(e.size() == 2 && e[1].kind == FlipEvent::Unused);

    e = run(4, [](Tick& k) { flight(k, 4, true, 9, 2.06); });        // lands straight after
    CHECK(e.size() == 2 && e[0].got && e[1].kind == FlipEvent::Unused);

    e = run(4, [](Tick& k) { flight(k, 0, false, 9); });             // normal aerial
    CHECK(e.empty());

    e = run(4, [](Tick& k) { k.worldWheels = 4; k.onGround = true; k.ballWheels = 1; k.ballDistance = 130; });
    CHECK(e.empty());                                                // driving into the ball

    e = run(4, [](Tick& k) { flight(k, 4, true, 9); if (k.t >= 2) k.ballDistance = 900; });
    CHECK(e.empty());                                                // wheels on something else

    e = run(4, [](Tick& k) {                                         // front pair, then back pair
        flight(k, 2, false, 9);
        k.wheelMask = k.ballWheels ? (k.t < 2.02 ? 3 : 12) : 0;
    });
    CHECK(e.size() == 1 && !e[0].got && e[0].wheelMask == 3 && e[0].everMask == 15);

    e = run(4, [](Tick& k) { flight(k, 3, false, 9); if (k.ballWheels) k.onGround = true; });
    CHECK(!e.empty() && e[0].got && e[0].wheels == 3);               // three wheels is enough

    std::printf(failures ? "%d failed\n" : "detector: all passed\n", failures);
    return failures != 0;
}
