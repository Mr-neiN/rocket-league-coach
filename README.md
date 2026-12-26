# Rocket League input coach

A Windows desktop app that grades your Rocket League mechanics as you practise and
tells you the one thing to fix next.

| Folder | Mechanics |
|---|---|
| Ground | Speedflip, half flip, wavedash |
| Air | Fast aerial, flip reset |
| Flicks | 45°, 90°, 180°, musty |

Speedflips, half flips and fast aerials are graded from your controller alone. The
others need the BakkesMod plugin in `plugin/`, because only the game knows where the
car and ball are.

## Run it

You need Windows and [Python 3](https://www.python.org/downloads/). There is nothing else
to install. Download the zip from the
[latest release](https://github.com/Mr-neiN/rocket-league-coach/releases/latest), unpack
it and double-click `coach.pyw`.

It reads DualSense, DualShock 4 and Xbox controllers, and only listens: it never sends
input to the game. Use the **Buttons** button if your controls differ from the defaults.

Your tries are saved next to the app in `history.jsonl` and `raw.jsonl`. Git ignores them.

## The plugin

The plugin only reads the game state, only works in free play and custom training, and
sends it to the app on your own PC (UDP port 49731).

1. Install [BakkesMod](https://bakkesmod.com).
2. Copy `FlipCoach.dll` from the release to `%APPDATA%\bakkesmod\bakkesmod\plugins`.
3. Start Rocket League with anti-cheat off, press F6 and enter `plugin load flipcoach`.

To build it yourself, install the Microsoft C++ Build Tools and run this. It uses the SDK
that comes with BakkesMod, and puts the DLL in `plugin\build`:

```powershell
powershell -ExecutionPolicy Bypass -File plugin\build.ps1
```

## Where the targets come from

How to do each move comes from published guides:
[45° flick](https://dignitas.gg/articles/how-to-master-the-45-degree-flick),
[other flicks](https://dignitas.gg/articles/a-rocket-league-guide-to-different-flicks-with-yukeo),
[wavedash](https://dignitas.gg/articles/wave-dashing-a-rocket-league-guide).
Gravity, flip and boost figures come from [RocketSim](https://github.com/ZealanL/RocketSim).

The grading limits, such as "turn 25-65°", are estimates, not official numbers. The
wavedash and flick limits have only been tested on simulated flights so far.

## Tests

```powershell
python test_engine.py
```

`build.ps1` also runs the plugin's own tests.

## License

[MIT](LICENSE)
