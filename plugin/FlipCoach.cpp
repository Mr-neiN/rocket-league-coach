// BakkesMod plugin: watches your car in free play and custom training, and tells the
// input coach window about them. It also draws guides: a ring and a gauge for
// flicks, and an aim marker after a reset. It only reads state; it never changes the game.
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
#include "bakkesmod/wrappers/canvaswrapper.h"
#include "bakkesmod/wrappers/GameEvent/ServerWrapper.h"
#include "bakkesmod/wrappers/GameObject/BallWrapper.h"
#include "bakkesmod/wrappers/GameObject/CameraWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarComponent/VehicleSimWrapper.h"
#include "bakkesmod/wrappers/GameObject/CarComponent/WheelWrapper.h"

#include "approach.h"
#include "flight.h"
#include "guides.h"
#include "launch.h"
#include "reset_detector.h"
#include "reset_follow.h"
#include "ring.h"

static constexpr unsigned short COACH_PORT = 49731;
// Bump v together with PLUGIN_VERSION in coach.pyw whenever the messages change.
static const char* HELLO = "{\"type\":\"hello\",\"v\":11}";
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
        // Listen on this PC only, and never wait: this runs inside the game.
        sockaddr_in here = to;
        here.sin_port = 0;
        u_long nonBlocking = 1;
        if (sock != INVALID_SOCKET) {
            bind(sock, reinterpret_cast<sockaddr*>(&here), sizeof here);
            ioctlsocket(sock, FIONBIO, &nonBlocking);
        }
        cvarManager->registerCvar("flipcoach_ring_size", "92", "Radius of the green flick ring. 0 hides it.", true,
                                  true, 0, true, 300);
        cvarManager->registerCvar("flipcoach_list", "1", "Show what a good shot needs. 0 hides it.", true, true, 0,
                                  true, 1);
        gameWrapper->RegisterDrawable([this](CanvasWrapper canvas) { draw(canvas); });
        gameWrapper->HookEventWithCallerPost<CarWrapper>(
            TICK, [this](CarWrapper car, void*, std::string) { onTick(car); });
        cvarManager->log("Flip coach loaded");
        send(HELLO);
        if (started && !coachIsOpen(COACH_PORT)) {
            const auto coach = savedCoach(gameWrapper->GetDataFolder() / "flipcoach.txt");
            if (!coach.empty())
                cvarManager->log(openCoach(coach) ? "Flip coach: opening the coach" : "Flip coach: couldn't open the coach");
        }
    }

    void onUnload() override {
        gameWrapper->UnhookEventPost(TICK);
        gameWrapper->UnregisterDrawables();
        if (sock != INVALID_SOCKET) closesocket(sock);
        if (started) WSACleanup();
    }

private:
    void send(const std::string& text) {
        if (sock != INVALID_SOCKET)
            sendto(sock, text.c_str(), int(text.size()), 0, reinterpret_cast<sockaddr*>(&to), sizeof to);
    }

    // The coach answers every hello with where the ball should be for the open flick, if any.
    void receive(double now) {
        char text[512];
        for (int i = 0; i < 8; ++i) {
            sockaddr_in from{};
            int size = sizeof from;
            const int n = recvfrom(sock, text, sizeof text - 1, 0, reinterpret_cast<sockaddr*>(&from), &size);
            if (n < 0 && WSAGetLastError() == WSAECONNRESET) continue;  // the coach isn't open
            if (n < 0) break;
            if (from.sin_port != to.sin_port) continue;
            text[n] = 0;
            if (auto lines = parseList(text)) needs = *lines;
            else if (auto g = parseGuide(text)) guide = *g;
            else if (std::string(text).rfind("ring", 0) == 0) ring = parseRing(text);
            ringAt = now;
        }
        if (now - ringAt > 3) {  // the coach was closed
            ring.reset();
            needs.clear();
            guide = Guide{};
        }
    }

    static void write(CanvasWrapper& canvas, const std::string& text, float x, float y, float scale) {
        const float half = canvas.GetStringSize(text, scale, scale).X / 2;
        canvas.SetPosition(Vector2F{x - half, y});
        canvas.DrawString(text, scale, scale, true);
    }

    // A bar from 0 to 180 degrees with the good part in green and a marker for where you are.
    void drawTurn(CanvasWrapper& canvas) {
        if (guide.kind != Guide::Turn || !turn.showing) return;
        const Vector2 screen = canvas.GetSize();
        const float scale = screen.Y / 720.0f, width = 360 * scale, height = 14 * scale;
        const float left = (screen.X - width) / 2, top = screen.Y * 0.7f;
        const float value = std::clamp(turn.value, 0.0f, 180.0f);
        const bool good = turn.value >= guide.from && turn.value <= guide.to;
        auto bar = [&](float from, float to, float grow, LinearColor color) {
            canvas.SetColor(color);
            canvas.SetPosition(Vector2F{left + width * from / 180, top - grow});
            canvas.FillBox(Vector2F{width * (to - from) / 180, height + 2 * grow});
        };
        bar(0, 180, 3 * scale, LinearColor{0, 0, 0, 150});
        bar(guide.from, guide.to, 0, LinearColor{40, 255, 110, good ? 255.0f : 110.0f});
        bar(std::max(0.0f, value - 1), std::min(180.0f, value + 1), 6 * scale, LinearColor{255, 255, 255, 255});
        const char* verb = guide.noseDown ? "Tip your nose down" : "Keep turning";
        std::string text = good ? "FLIP" : turn.value < guide.from ? verb : "Too far";
        if (turn.flipped) text = "Flipped at " + std::to_string(int(std::lround(turn.value))) + " degrees";
        canvas.SetColor(good ? LinearColor{40, 255, 110, 255} : LinearColor{255, 255, 255, 255});
        write(canvas, text, screen.X / 2.0f, top + height + 8 * scale, 1.4f * scale);
    }

    // A green ring where the nose should point to catch the ball, and a white dot where it points now.
    void drawAim(CanvasWrapper& canvas) {
        if (guide.kind != Guide::Aim || !detector.holding()) return;
        CarWrapper car = gameWrapper->GetLocalCar();
        ServerWrapper server = gameWrapper->GetCurrentGameState();
        CameraWrapper camera = gameWrapper->GetCamera();
        if (car.IsNull() || server.IsNull() || camera.IsNull()) return;
        BallWrapper ball = server.GetBall();
        if (ball.IsNull()) return;
        const Vector a = car.GetLocation(), b = ball.GetLocation(), va = car.GetVelocity(), vb = ball.GetVelocity();
        const Vector nose = forwardOf(car.GetRotation());
        const auto aim = aimAfterReset({b.X - a.X, b.Y - a.Y, b.Z - a.Z}, {vb.X - va.X, vb.Y - va.Y, vb.Z - va.Z},
                                       {nose.X, nose.Y, nose.Z});
        if (!aim) return;

        const Vector2 screen = canvas.GetSize();
        const float scale = screen.Y / 720.0f, reach = std::max(aim->distance, 500.0f);
        const Rotator view = camera.GetRotation();
        const Vector eye = camera.GetLocation(), look = forwardOf(view), right = rightOf(view), up = upOf(view);
        // Where a direction from the car lands on the screen. Off-screen spots are held at the edge.
        auto place = [&](float x, float y, float z, bool& inside) {
            const Vector p(a.X + x * reach, a.Y + y * reach, a.Z + z * reach);
            const Vector d(p.X - eye.X, p.Y - eye.Y, p.Z - eye.Z);
            const float margin = 60 * scale;
            if (dot(d, look) > 10) {
                const Vector2F s = canvas.ProjectF(p);
                inside = s.X > margin && s.X < screen.X - margin && s.Y > margin && s.Y < screen.Y - margin;
                if (inside) return s;
            }
            inside = false;
            float sx = dot(d, right), sy = -dot(d, up);
            const float halfX = screen.X / 2.0f - margin, halfY = screen.Y / 2.0f - margin;
            const float grow = std::max({std::fabs(sx) / halfX, std::fabs(sy) / halfY, 0.001f});
            return Vector2F{screen.X / 2.0f + sx / grow, screen.Y / 2.0f + sy / grow};
        };
        bool targetInside = false, noseInside = false;
        const Vector2F target = place(aim->direction.x, aim->direction.y, aim->direction.z, targetInside);
        const Vector2F dotAt = place(nose.X, nose.Y, nose.Z, noseInside);
        const bool good = aim->off <= 20;

        canvas.SetColor(LinearColor{255, 255, 255, 120});
        canvas.DrawLine(dotAt, target, 2 * scale);
        canvas.SetColor(LinearColor{40, 255, 110, 255});
        const float radius = 32 * scale;
        for (int i = 0; i < 32; ++i) {
            const float p = 6.2831853f * i / 32, q = 6.2831853f * (i + 1) / 32;
            canvas.DrawLine(Vector2F{target.X + radius * std::cos(p), target.Y + radius * std::sin(p)},
                            Vector2F{target.X + radius * std::cos(q), target.Y + radius * std::sin(q)},
                            (good ? 6 : 3) * scale);
        }
        write(canvas, good ? "BOOST" : "Nose here", target.X, target.Y + radius + 4 * scale, 1.4f * scale);
        const float half = 5 * scale;
        canvas.SetColor(LinearColor{255, 255, 255, 255});
        canvas.SetPosition(Vector2F{dotAt.X - half, dotAt.Y - half});
        canvas.FillBox(Vector2F{2 * half, 2 * half});
    }

    void drawList(CanvasWrapper& canvas) {
        CVarWrapper show = cvarManager->getCvar("flipcoach_list");
        if (needs.empty() || !show || !show.getBoolValue()) return;
        const Vector2 screen = canvas.GetSize();
        const float scale = screen.Y / 720.0f, row = 20 * scale, left = screen.X * 0.02f, top = screen.Y * 0.3f;
        float width = canvas.GetStringSize("What you need", scale, scale).X;
        for (const auto& line : needs) width = std::max(width, canvas.GetStringSize(line, scale, scale).X);
        canvas.SetColor(LinearColor{0, 0, 0, 150});
        canvas.SetPosition(Vector2F{left - 8 * scale, top - 6 * scale});
        canvas.FillBox(Vector2F{width + 16 * scale, row * (needs.size() + 1) + 12 * scale});
        canvas.SetColor(LinearColor{40, 255, 110, 255});
        canvas.SetPosition(Vector2F{left, top});
        canvas.DrawString("What you need", scale, scale);
        canvas.SetColor(LinearColor{255, 255, 255, 255});
        for (size_t i = 0; i < needs.size(); ++i) {
            canvas.SetPosition(Vector2F{left, top + row * (i + 1)});
            canvas.DrawString(needs[i], scale, scale);
        }
    }

    void draw(CanvasWrapper canvas) {
        if (gameWrapper->IsInFreeplay() || gameWrapper->IsInCustomTraining()) {
            drawList(canvas);
            drawTurn(canvas);
            drawAim(canvas);
        }
        if (!ring || !(gameWrapper->IsInFreeplay() || gameWrapper->IsInCustomTraining())) return;
        CarWrapper car = gameWrapper->GetLocalCar();
        ServerWrapper server = gameWrapper->GetCurrentGameState();
        CameraWrapper camera = gameWrapper->GetCamera();
        CVarWrapper size = cvarManager->getCvar("flipcoach_ring_size");
        if (car.IsNull() || server.IsNull() || camera.IsNull() || !size) return;
        BallWrapper ball = server.GetBall();
        const float radius = size.getFloatValue();
        // Only while driving on the floor: the spot matters at the moment you jump.
        if (ball.IsNull() || radius <= 0 || !car.IsOnGround() || upOf(car.GetRotation()).Z < 0.95f) return;

        const Vector a = car.GetLocation(), b = ball.GetLocation();
        const float yaw = float(car.GetRotation().Yaw * M_PI / 32768.0);
        const float dx = b.X - a.X, dy = b.Y - a.Y, c = std::cos(yaw), s = std::sin(yaw);
        if (std::hypot(dx, dy) > 1000) return;
        const bool good = ring->good(dx * c + dy * s, -dx * s + dy * c);

        const Vector eye = camera.GetLocation(), look = forwardOf(camera.GetRotation());
        const auto points = ringPoints(a.X, a.Y, yaw, ring->ahead, radius);
        canvas.SetColor(LinearColor{40, 255, 110, good ? 255.0f : 190.0f});
        for (int i = 0; i < RING_POINTS; ++i) {
            const auto &p = points[i], &q = points[(i + 1) % RING_POINTS];
            const Vector from(p[0], p[1], a.Z - 15), to3(q[0], q[1], a.Z - 15);
            // Anything behind the camera would be drawn mirrored on the screen.
            if (dot(Vector(from.X - eye.X, from.Y - eye.Y, from.Z - eye.Z), look) < 10 ||
                dot(Vector(to3.X - eye.X, to3.Y - eye.Y, to3.Z - eye.Z), look) < 10)
                continue;
            canvas.DrawLine(canvas.ProjectF(from), canvas.ProjectF(to3), good ? 6.0f : 3.0f);
        }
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
        receive(k.t);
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
        // The live feed for watch.py: 60 a second, plus the exact moment anything changes.
        // Bit 8, the jump button, is only for the feed: the flight recorder takes any bit as a jump.
        FlightTick live = air;
        live.flags |= in.Jump ? 8 : 0;
        if (k.t - lastFrame > 0.012 || live.flags != sentFlags || air.wheels != sentWheels) {
            lastFrame = k.t;
            sentFlags = live.flags;
            sentWheels = air.wheels;
            send("{\"type\":\"frame\",\"point\":" + point(live) + "}");
        }
        if (auto done = flights.feed(air)) report(*done);
        turn.feed(k.worldWheels, k.jumped, k.doubleJumped || k.dodging, air.yaw, air.pitch, k.ballDistance < 300,
                  guide.noseDown);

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
    static std::string point(const FlightTick& p) {
        char item[256];
        std::snprintf(item, sizeof item,
                          "[%.3f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.1f,%.1f,%.1f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%d,%d,%.2f,%.2f,%d]",
                          p.t, p.car[0], p.car[1], p.car[2], p.carVel[0], p.carVel[1], p.carVel[2],
                          p.yaw, p.pitch, p.roll, p.ball[0], p.ball[1], p.ball[2], p.ballVel[0], p.ballVel[1],
                          p.ballVel[2], p.wheels, p.flags, p.stickForward, p.stickRight, p.boosting ? 1 : 0);
        return item;
    }

    void report(const std::vector<FlightTick>& flight) {
        std::string full = "{\"type\":\"flight\",\"points\":[";
        for (size_t i = 0; i < flight.size(); ++i) full += (i ? "," : "") + point(flight[i]);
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
    double lastHello = 0, lastFrame = 0;
    int sentFlags = 0, sentWheels = 0;
    std::optional<RingTarget> ring;
    std::vector<std::string> needs;
    Guide guide;
    TurnTracker turn;
    double ringAt = 0;
    bool started = false;
    SOCKET sock = INVALID_SOCKET;
    sockaddr_in to{};
};

BAKKESMOD_PLUGIN(FlipCoach, "Flip coach", "0.12", PLUGINTYPE_FREEPLAY | PLUGINTYPE_CUSTOM_TRAINING)
