// BakkesMod plugin: watches your car in free play and custom training, and tells the
// input coach window about flip resets. It only reads state; it never changes the game.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _USE_MATH_DEFINES
#include <winsock2.h>
#include <ws2tcpip.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <string>

#include "bakkesmod/plugin/bakkesmodplugin.h"
#include "bakkesmod/wrappers/arraywrapper.h"
#include "bakkesmod/wrappers/GameEvent/ServerWrapper.h"
#include "bakkesmod/wrappers/GameObject/BallWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarComponent/VehicleSimWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarComponent/WheelWrapper.h"

#include "approach.h"
#include "flight.h"
#include "reset_detector.h"
#include "reset_follow.h"

static constexpr unsigned short COACH_PORT = 49731;
// Bump v together with PLUGIN_VERSION in coach.pyw whenever the messages change.
static const char* HELLO = "{\"type\":\"hello\",\"v\":7}";
static const char* TICK = "Function TAGame.Car_TA.SetVehicleInput";

static Vector upOf(Rotator r) {
    const double k = M_PI / 32768.0;
    const double p = r.Pitch * k, y = r.Yaw * k, l = r.Roll * k;
    return Vector(float(-cos(l) * sin(p) * cos(y) - sin(l) * sin(y)),
                  float(-cos(l) * sin(p) * sin(y) + sin(l) * cos(y)),
                  float(cos(l) * cos(p)));
}

static Vector forwardOf(Rotator r) {
    const double k = M_PI / 32768.0;
    return Vector(float(cos(r.Pitch * k) * cos(r.Yaw * k)), float(cos(r.Pitch * k) * sin(r.Yaw * k)),
                  float(sin(r.Pitch * k)));
}

static Vector rightOf(Rotator r) {
    const double k = M_PI / 32768.0;
    const double p = r.Pitch * k, y = r.Yaw * k, l = r.Roll * k;
    return Vector(float(sin(l) * sin(p) * cos(y) - cos(l) * sin(y)),
                  float(sin(l) * sin(p) * sin(y) + cos(l) * cos(y)), float(-sin(l) * cos(p)));
}

static float dot(Vector a, Vector b) { return a.X * b.X + a.Y * b.Y + a.Z * b.Z; }

class FlipCoach : public BakkesMod::Plugin::BakkesModPlugin {
public:
    void onLoad() override {
        WSADATA data;
        started = WSAStartup(MAKEWORD(2, 2), &data) == 0;
        sock = started ? socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP) : INVALID_SOCKET;
        to.sin_family = AF_INET;
        to.sin_port = htons(COACH_PORT);
        inet_pton(AF_INET, "127.0.0.1", &to.sin_addr);  // this PC only
        gameWrapper->HookEventWithCallerPost<CarWrapper>(
            TICK, [this](CarWrapper car, void*, std::string) { onTick(car); });
        cvarManager->log("Flip coach loaded");
        send(HELLO);
    }

    void onUnload() override {
        gameWrapper->UnhookEventPost(TICK);
        if (sock != INVALID_SOCKET) closesocket(sock);
        if (started) WSACleanup();
    }

private:
    void send(const std::string& text) {
        if (sock != INVALID_SOCKET)
            sendto(sock, text.c_str(), int(text.size()), 0, reinterpret_cast<sockaddr*>(&to), sizeof to);
    }

    void onTick(CarWrapper car) {
        if (!(gameWrapper->IsInFreeplay() || gameWrapper->IsInCustomTraining()) || car.IsNull()) return;
        CarWrapper mine = gameWrapper->GetLocalCar();
        if (mine.IsNull() || mine.memory_address != car.memory_address) return;
        ServerWrapper server = gameWrapper->GetCurrentGameState();
        if (server.IsNull()) return;
        BallWrapper ball = server.GetBall();
        VehicleSimWrapper sim = car.GetVehicleSim();
        if (ball.IsNull() || sim.IsNull()) return;

        LARGE_INTEGER now, rate;
        QueryPerformanceCounter(&now);
        QueryPerformanceFrequency(&rate);
        Tick k;
        k.t = double(now.QuadPart) / double(rate.QuadPart);

        auto wheels = sim.GetWheels();
        if (wheels.IsNull()) return;
        for (int i = 0; i < wheels.Count(); ++i) {
            WheelWrapper wheel = wheels.Get(i);
            if (wheel.IsNull()) continue;
            const WheelContactData c = wheel.GetContact();
            if (c.bHasContactWithWorldGeometry) ++k.worldWheels;
            else if (c.bHasContact) {
                ++k.ballWheels;
                const Vector at = wheel.GetLocalRestPosition();  // X forward, Y right
                k.wheelMask |= 1 << ((at.X > 0 ? 0 : 2) + (at.Y > 0 ? 1 : 0));
            }
        }

        const Vector a = car.GetLocation(), b = ball.GetLocation();
        const Vector va = car.GetVelocity(), vb = ball.GetVelocity();
        Vector toBall(b.X - a.X, b.Y - a.Y, b.Z - a.Z);
        k.ballDistance = std::sqrt(dot(toBall, toBall));
        if (k.ballDistance > 1) {
            toBall = Vector(toBall.X / k.ballDistance, toBall.Y / k.ballDistance, toBall.Z / k.ballDistance);
            const float c = -dot(upOf(car.GetRotation()), toBall);
            k.angle = float(std::acos(std::clamp(c, -1.0f, 1.0f)) * 180.0 / M_PI);
            k.closingSpeed = dot(Vector(va.X - vb.X, va.Y - vb.Y, va.Z - vb.Z), toBall);
        }
        k.onGround = car.IsOnGround();
        k.jumped = car.GetbJumped() != 0;
        k.doubleJumped = car.GetbDoubleJumped() != 0;
        k.dodging = car.IsDodging();

        if (k.t - lastHello > 1) {
            lastHello = k.t;
            send(HELLO);
        }
        ApproachTick step;
        step.t = k.t;
        step.angle = k.angle;
        step.distance = k.ballDistance;
        step.ballForward = dot(forwardOf(car.GetRotation()), toBall) * k.ballDistance;
        step.ballRight = dot(rightOf(car.GetRotation()), toBall) * k.ballDistance;
        step.closing = k.closingSpeed;
        step.carUp = va.Z;
        step.ballUp = vb.Z;
        approach.feed(step, k.worldWheels > 0);

        FlightTick air;
        const Rotator r = car.GetRotation();
        const ControllerInput in = car.GetInput();
        air.t = k.t;
        air.car[0] = a.X; air.car[1] = a.Y; air.car[2] = a.Z;
        air.carVel[0] = va.X; air.carVel[1] = va.Y; air.carVel[2] = va.Z;
        air.yaw = float(r.Yaw * 180.0 / 32768.0);
        air.pitch = float(r.Pitch * 180.0 / 32768.0);
        air.roll = float(r.Roll * 180.0 / 32768.0);
        air.ball[0] = b.X; air.ball[1] = b.Y; air.ball[2] = b.Z;
        air.ballVel[0] = vb.X; air.ballVel[1] = vb.Y; air.ballVel[2] = vb.Z;
        air.wheels = k.worldWheels;
        air.flags = (k.jumped ? 1 : 0) | (k.doubleJumped ? 2 : 0) | (k.dodging ? 4 : 0);
        air.stickForward = in.DodgeForward;
        air.stickRight = in.DodgeStrafe;
        air.boosting = in.HoldingBoost || in.ActivateBoost;
        if (auto done = flights.feed(air)) report(*done);

        const FollowTick now2 = followTick(car, k.t, a, b, va, vb);
        if (auto e = detector.feed(k)) {
            report(*e);
            if (e->kind == FlipEvent::Touch && e->got) follow.reset(k.t - e->seconds);
            if (e->kind == FlipEvent::Used) follow.flip(now2, e->seconds);
            if (e->kind == FlipEvent::Unused)
                if (auto f = follow.land(k.t)) report(*f);
        }
        if (auto f = follow.feed(now2)) report(*f);
    }

    static FollowTick followTick(CarWrapper& car, double t, Vector a, Vector b, Vector va, Vector vb) {
        // Flips push along the ground relative to where the nose points, whatever the car's roll.
        const double yaw = car.GetRotation().Yaw * M_PI / 32768.0;
        const float c = float(std::cos(yaw)), s = float(std::sin(yaw)), dx = b.X - a.X, dy = b.Y - a.Y;
        const ControllerInput in = car.GetInput();
        FollowTick f;
        f.t = t;
        f.ahead = dx * c + dy * s;
        f.right = -dx * s + dy * c;
        f.above = b.Z - a.Z;
        f.carLocal = {va.X * c + va.Y * s, -va.X * s + va.Y * c, va.Z};
        f.ballLocal = {vb.X * c + vb.Y * s, -vb.X * s + vb.Y * c, vb.Z};
        f.ballPos = {b.X, b.Y, b.Z};
        f.ballVel = {vb.X, vb.Y, vb.Z};
        f.stickForward = in.DodgeForward;
        f.stickRight = in.DodgeStrafe;
        f.yaw = float(yaw * 180.0 / M_PI);
        f.pitch = float(car.GetRotation().Pitch * 180.0 / 32768.0);
        f.boosting = in.HoldingBoost || in.ActivateBoost;
        return f;
    }

    // [time, ball ahead, right, above, car velocity x3, ball velocity x3, yaw, pitch, boosting]
    static std::string point(const FollowTick& f) {
        char text[192];
        std::snprintf(text, sizeof text, "[%.2f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%d]", f.t, f.ahead,
                      f.right, f.above, f.carLocal.x, f.carLocal.y, f.carLocal.z, f.ballLocal.x,
                      f.ballLocal.y, f.ballLocal.z, f.yaw, f.pitch, f.boosting ? 1 : 0);
        return text;
    }

    void report(const FollowEvent& e) {
        char text[512];
        std::snprintf(text, sizeof text,
                      "{\"type\":\"follow\",\"used\":%s,\"hit\":%s,\"seconds\":%.3f,\"ahead\":%.0f,\"right\":%.0f,"
                      "\"above\":%.0f,\"stick_forward\":%.2f,\"stick_right\":%.2f,\"hit_delay\":%.3f,"
                      "\"speed_before\":%.0f,\"ball\":[%.0f,%.0f,%.0f],\"velocity\":[%.0f,%.0f,%.0f],\"contact\":%.0f",
                      e.used ? "true" : "false", e.hit ? "true" : "false", e.seconds, e.at.ahead, e.at.right,
                      e.at.above, e.at.stickForward, e.at.stickRight, e.hitDelay, e.speedBefore, e.ballPos.x,
                      e.ballPos.y, e.ballPos.z, e.ballVel.x, e.ballVel.y, e.ballVel.z, e.contact);
        std::string full = std::string(text) + ",\"moving\":" + point(e.at) + ",\"track\":[";
        for (size_t i = 0; i < e.track.size(); ++i) full += (i ? "," : "") + point(e.track[i]);
        send(full + "]}");
        cvarManager->log(std::string("Flip coach: ") + text + "}");
    }

    // Field order must match P in flights.py.
    void report(const std::vector<FlightTick>& flight) {
        std::string full = "{\"type\":\"flight\",\"points\":[";
        char item[256];
        for (size_t i = 0; i < flight.size(); ++i) {
            const FlightTick& p = flight[i];
            std::snprintf(item, sizeof item,
                          "%s[%.3f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.1f,%.1f,%.1f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%d,%d,%.2f,%.2f,%d]",
                          i ? "," : "", p.t, p.car[0], p.car[1], p.car[2], p.carVel[0], p.carVel[1], p.carVel[2],
                          p.yaw, p.pitch, p.roll, p.ball[0], p.ball[1], p.ball[2], p.ballVel[0], p.ballVel[1],
                          p.ballVel[2], p.wheels, p.flags, p.stickForward, p.stickRight, p.boosting ? 1 : 0);
            full += item;
        }
        send(full + "]}");
    }

    void report(const FlipEvent& e) {
        static const char* names[] = {"touch", "used", "unused"};
        char text[256];
        std::snprintf(text, sizeof text,
                      "{\"type\":\"%s\",\"got\":%s,\"wheels\":%d,\"angle\":%.1f,\"speed\":%.0f,\"seconds\":%.3f,"
                      "\"mask\":%d,\"ever\":%d,\"ground\":%s",
                      names[e.kind], e.got ? "true" : "false", e.wheels, e.angle, e.closingSpeed, e.seconds,
                      e.wheelMask, e.everMask, e.sawGround ? "true" : "false");
        std::string full = text;
        if (e.kind == FlipEvent::Touch) {
            // [seconds before the touch, angle, distance, ball forward, right, closing, car up, ball up]
            full += ",\"approach\":[";
            bool first = true;
            for (const ApproachTick& p : approach.before(e.touchAt)) {
                char item[128];
                std::snprintf(item, sizeof item, "%s[%.3f,%.1f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f]", first ? "" : ",",
                              p.t, p.angle, p.distance, p.ballForward, p.ballRight, p.closing, p.carUp, p.ballUp);
                full += item;
                first = false;
            }
            full += "]";
        }
        send(full + "}");
        cvarManager->log(std::string("Flip coach: ") + text + "}");
    }

    Approach approach;
    ResetDetector detector;
    ResetFollow follow;
    FlightRecorder flights;
    double lastHello = 0;
    bool started = false;
    SOCKET sock = INVALID_SOCKET;
    sockaddr_in to{};
};

BAKKESMOD_PLUGIN(FlipCoach, "Flip coach", "0.7", PLUGINTYPE_FREEPLAY | PLUGINTYPE_CUSTOM_TRAINING)
