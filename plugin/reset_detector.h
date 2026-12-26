// Works out flip resets from per-tick car state. No game or Windows code, so it can be tested alone.
#pragma once
#include <optional>

struct Tick {
    double t = 0;             // seconds
    int worldWheels = 0;      // wheels touching the arena
    int ballWheels = 0;       // wheels touching something that isn't the arena
    int wheelMask = 0;        // which ones: 1 front left, 2 front right, 4 back left, 8 back right
    float ballDistance = 1e9f; // car centre to ball centre, in game units
    float angle = 0;          // degrees between the car's underside and the ball
    float closingSpeed = 0;   // game units per second towards the ball
    bool onGround = false;    // the game's own flag; also true when wheels rest on the ball
    bool jumped = false;
    bool doubleJumped = false;
    bool dodging = false;
};

struct FlipEvent {
    enum Kind { Touch, Used, Unused } kind;
    bool got = false;
    int wheels = 0;           // most at the same moment
    int wheelMask = 0;        // which wheels those were
    int everMask = 0;         // every wheel that touched at any point
    double touchAt = 0;       // when the wheels first met the ball
    bool sawGround = false;   // the game counted it as landing
    float angle = 0;
    float closingSpeed = 0;
    double seconds = 0;       // time since the reset, for Touch with got, and Used
};

class ResetDetector {
public:
    std::optional<FlipEvent> feed(const Tick& k) {
        std::optional<FlipEvent> out;
        const bool cleared = (prev.jumped && !k.jumped) || (prev.doubleJumped && !k.doubleJumped);
        const bool flipped = (!prev.doubleJumped && k.doubleJumped) || (!prev.dodging && k.dodging);
        const bool touching = k.ballWheels > 0 && k.ballDistance < NEAR_BALL;

        if (k.worldWheels > 0) {
            if (active) {
                out = finish();  // if it was a reset, the next tick reports it as unused
            } else if (hasReset) {
                out = FlipEvent{FlipEvent::Unused};
                hasReset = false;
                usedAt = -1;
            }
            lastWorld = k.t;
        } else if (k.t - lastWorld > MIN_AIR) {
            if (touching && !active) {
                // Angle and speed come from the tick before, while the hit hasn't changed them.
                active = true;
                touch = FlipEvent{FlipEvent::Touch};
                touch.touchAt = k.t;
                touch.angle = prev.angle;
                touch.closingSpeed = prev.closingSpeed;
            }
            if (active) {
                if (touching) {
                    lastTouch = k.t;
                    if (k.ballWheels > touch.wheels) {
                        touch.wheels = k.ballWheels;
                        touch.wheelMask = k.wheelMask;
                    }
                    touch.everMask |= k.wheelMask;
                    touch.sawGround |= k.onGround;
                }
                if (cleared || (touching && k.onGround)) {
                    touch.got = true;
                    resetAt = k.t;
                }
                if (flipped && touch.got) usedAt = k.t;
                if (k.t - lastTouch > SETTLE) out = finish();
            } else if (hasReset && (flipped || usedAt >= 0)) {
                out = FlipEvent{FlipEvent::Used};
                out->seconds = (usedAt >= 0 ? usedAt : k.t) - resetAt;
                hasReset = false;
                usedAt = -1;
            }
        }
        if (out && out->kind == FlipEvent::Touch && out->got) out->seconds = k.t - resetAt;
        prev = k;
        return out;
    }

    // True from the moment of a reset until you flip or land.
    bool holding() const { return (hasReset || (active && touch.got)) && usedAt < 0; }

private:
    static constexpr float NEAR_BALL = 220;   // ball radius is about 92
    static constexpr double MIN_AIR = 0.25, SETTLE = 0.1;

    std::optional<FlipEvent> finish() {
        active = false;
        if (touch.got) hasReset = true; else usedAt = -1;
        if (!touch.got && touch.wheels < 2) return std::nullopt;  // a stray one-wheel graze
        return touch;
    }

    Tick prev;
    FlipEvent touch{FlipEvent::Touch};
    bool active = false, hasReset = false;
    double lastWorld = -1e9, lastTouch = 0, resetAt = 0, usedAt = -1;
};
