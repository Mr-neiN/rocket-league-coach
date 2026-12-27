# Rocket League input coach

A Windows desktop app that grades your Rocket League mechanics as you practise and
tells you the one thing to fix next.

| Folder | Mechanics |
|---|---|
| Ground | Speedflip, half flip, wavedash, wall dash, zap dash |
| Air | Fast aerial, flip reset, ground-to-air and wall-to-air dribble |
| Flicks | 45°, 90°, 180°, musty |
| Shots | Power shot, double tap, Kuxir pinch |
| Background | Recoveries, ball carrying |

Background mechanics are graded quietly while you practise anything else. Open their tab to
see how your last 20 went. The others are graded only while their own tab is open.

The coach opens on **Today**: three things to practise, 15 tries each. It picks what scores
lowest, what's slipping and what you haven't done for a while, and moves on to the next by
itself. **Progress** shows how your average has changed for every mechanic.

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

When it opens, the coach asks GitHub whether there's a newer release, and nothing else is sent.
If there is one, an **Update** button shows on **Today**. It only installs when you click it, keeps
your tries and settings, and puts the old version in `previous`. To stop it asking, turn off
**Check for updates** under **Buttons**. A git checkout never downloads updates; it restarts by
itself when its files change.

Your tries are saved next to the app in `history.jsonl` and `raw.jsonl`. Git ignores them.

## The plugin

The plugin reads the game state, sends it to the app on your own PC (UDP port 49731) and
draws guides on your screen. It never controls your car, and only works in free play and
custom training.

1. Install [BakkesMod](https://bakkesmod.com).
2. Copy `FlipCoach.dll` from the release to `%APPDATA%\bakkesmod\bakkesmod\plugins`.
3. Start Rocket League with anti-cheat off, press F6 and enter `plugin load flipcoach`.

BakkesMod loads it by itself from then on if you add `plugin load flipcoach` to
`%APPDATA%\bakkesmod\bakkesmod\cfg\plugins.cfg`. The plugin then opens the coach with the
game, once you've opened the coach yourself one time. To stop that, turn off **Open with the
game** under **Buttons**.

To update it, enter `plugin unload flipcoach`, replace the file, then load it again.

To build it yourself, install the Microsoft C++ Build Tools and run this. It uses the SDK
that comes with BakkesMod, and puts the DLL in `plugin\build`:

```powershell
powershell -ExecutionPolicy Bypass -File plugin\build.ps1
```

For flicks, the plugin draws a green ring on the ground. Line the ball's own ground ring up
with it before you jump; it gets thicker when the ball is in the right place. If the sizes
don't match, change it in the F6 console, for example `flipcoach_ring_size 100` (0 hides it).
It also lists what a good shot needs on the left of the screen; `flipcoach_list 0` hides that.

While the **Ball carrying** tab is open, the same ring shows where to keep the ball. It turns thin
when the ball starts to creep away.

Two more guides help while you're in the air:

- **Flicks:** a bar shows how far you've turned, or how far your nose is down for a musty.
  Flip when the marker is in the green part.
- **Flip reset:** after a reset, a green ring shows where to point your nose to catch the
  ball, and a white dot shows where it points now. Boost when they meet.

The **Guides** button in the coach turns the rings and the bar on and off.

## Where the targets come from

There are no official numbers for most of this. [TARGETS.md](TARGETS.md) lists every target,
its source, and whether it was measured, taken from a guide or estimated.

## Tests

```powershell
python test_engine.py
python test_watch.py
python test_plan.py
python test_update.py
```

`build.ps1` also runs the plugin's own tests.

## License

[MIT](LICENSE)
