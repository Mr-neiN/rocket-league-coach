#include "approach.h"
#include "flight.h"
#include "guides.h"
#include "reset_detector.h"
#include "ring.h"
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

static void ringTests() {
    const auto r = parseRing("ring 89 78 100 20");      // exactly what coach.pyw sends for a musty
    CHECK(r && r->ahead == 89 && r->good(80, -19) && !r->good(70, 0) && !r->good(89, 25));
    for (const char* bad : {"ring off", "", "ring 1 2 3", "ring 1 2 3 4 5", "ring nan 0 1 1", "ring 9999 0 1 1"})
        CHECK(!parseRing(bad));
    const auto l = parseList("list Ball: 78 cm\nFlip: straight back");
    CHECK(l && l->size() == 2 && (*l)[1] == "Flip: straight back");
    CHECK(parseList("list ") && parseList("list ")->empty() && !parseList("ring off"));
    const auto p = ringPoints(1000, 2000, 1.5707963f, 90, 92);   // nose toward +y
    float x = 0, y = 0;
    for (const auto& q : p) { x += q[0] / RING_POINTS; y += q[1] / RING_POINTS; }
    CHECK(std::fabs(x - 1000) < 0.1f && std::fabs(y - 2090) < 0.1f);
    CHECK(std::fabs(std::hypot(p[7][0] - x, p[7][1] - y) - 92) < 0.1f);
}

static void guideTests() {
    const auto g = parseGuide("guide turn 90 150 1");           // what coach.pyw sends for a musty
    CHECK(g && g->kind == Guide::Turn && g->from == 90 && g->to == 150 && g->noseDown);
    CHECK(parseGuide("guide aim")->kind == Guide::Aim && parseGuide("guide off")->kind == Guide::Off);
    for (const char* bad : {"ring off", "guide", "guide turn 90", "guide turn 150 90 0", "guide turn nan 90 0"})
        CHECK(!parseGuide(bad));

    CHECK(std::fabs(turnedBy(170, -170) - 20) < 0.01f && std::fabs(turnedBy(0, 200) - 160) < 0.01f);
    CHECK(std::fabs(noseDownBy(30, 30, -40) - 40) < 0.01f);
    CHECK(std::fabs(noseDownBy(30, -150, -70) - 110) < 0.01f);  // past straight down the yaw reads reversed

    TurnTracker t;
    t.feed(4, false, false, 10, 0, true, false);
    CHECK(!t.showing);
    t.feed(0, true, false, 10, 0, true, false);
    t.feed(0, true, false, 60, 0, false, false);
    CHECK(t.showing && !t.flipped && std::fabs(t.value - 50) < 0.01f);
    t.feed(0, true, true, 100, 0, false, false);
    t.feed(0, true, true, 170, 0, false, false);
    CHECK(t.flipped && std::fabs(t.value - 90) < 0.01f);        // held at the flip
    t.feed(4, false, false, 170, 0, true, false);
    t.feed(0, true, false, 170, 0, false, false);
    CHECK(!t.showing);                                          // no ball on the car this time

    // Boosting along the marker, after the time it takes to turn, must bring the car to the ball.
    for (Vec3 drift : {Vec3{300, 0, 0}, Vec3{0, -250, 200}, Vec3{-300, 200, 100}}) {
        const Vec3 gap{0, 0, 170};
        const auto a = aimAfterReset(gap, drift, {1, 0, 0});
        CHECK(a.has_value());
        float nearest = 1e9f;
        const float turn = turnTime(a->off / DEG);
        for (float s = turn; s < 2; s += 0.01f) {
            const float push = 0.5f * 1058 * (s - turn) * (s - turn);
            const float x = gap.x + drift.x * s - a->direction.x * push, y = gap.y + drift.y * s - a->direction.y * push,
                        z = gap.z + drift.z * s - a->direction.z * push;
            nearest = std::min(nearest, std::sqrt(x * x + y * y + z * z));
        }
        CHECK(nearest <= 165);
    }
    CHECK(!aimAfterReset({0, 0, 150}, {20, 0, 0}, {1, 0, 0}));  // still close: just flip
    CHECK(aimAfterReset({0, 0, 300}, {0, 0, 100}, {0, 0, 1})->off < 0.1f);

    ResetDetector d;                                            // the marker shows from reset to flip
    bool before = false, during = false, after = false;
    for (int i = 0; i < 360; ++i) {
        Tick k;
        k.t = i / 120.0;
        flight(k, 4, true, 2.6);
        d.feed(k);
        if (k.t < 1.95) before |= d.holding();
        if (k.t > 2.1 && k.t < 2.55) during |= d.holding();
        if (k.t > 2.65) after |= d.holding();
    }
    CHECK(!before && during && !after);
}

int main() {
    guideTests();
    ringTests();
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
