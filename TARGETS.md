# Where the targets come from

**Measured** means someone timed or simulated it. **Guide** means a guide states it without
saying how it was measured. **Own tries** means recorded with this coach. **Estimate** means
nobody seems to have published a number.

There are no official numbers for technique. The one official rule here is the flip reset's.

| Mechanic | Target | Kind | Source |
|---|---|---|---|
| Speedflip: second jump | under 150 ms | Measured: 140 ms | [SpeedFlipple](https://speedflipple.com/learn/speedflip) |
| Speedflip: cancel | under 100 ms | Measured: 50 ms, "within a tenth of a second". Another trainer teaches 75 ms and flags over 120 | SpeedFlipple, [keymap.io](https://keymap.io/games/rocket-league/speed-flip/) |
| Speedflip: angle | 20-50 degrees | Measured best 30-50. Guides say 15-30 and 20-45 | SpeedFlipple, keymap.io, [trophi.ai](https://www.trophi.ai/post/how-to-speed-flip-in-rocket-league/) |
| Half flip: second jump | under 200 ms | Measured 50 ms; the limit is an estimate | [SpeedFlipple](https://speedflipple.com/learn/half-flip) |
| Half flip: cancel | 230-380 ms | Measured 360 ms. RocketSim's flip physics turns the car 180 degrees at about 300 | SpeedFlipple, [RocketSim](https://github.com/ZealanL/RocketSim) |
| Half flip: air roll | by 450 ms | Measured: 30 ms after the cancel | SpeedFlipple |
| Fast aerial: hold first jump | 150 ms or more | Physics: holding helps up to 200 ms | RocketSim, [LearnRL](https://learnrl.com/mechanics/fast-aerial) |
| Fast aerial: second jump | under 300 ms | Measured 220 ms; a guide says 250-400 | [SpeedFlipple](https://speedflipple.com/learn/fast-aerial), [RL Help](https://www.rocketleague-help.com/fast-aerial) |
| Fast aerial: boost | by 100 ms | Measured: 80 ms | SpeedFlipple |
| Wavedash: tilt | 8-70 degrees | Guide says 60-70; own tries kept full speed up to 46 | [GamePress United](https://www.gamepressunited.com/rocket-league-blog/complete-wavedash-tutorial/) |
| Wavedash: speed gained | 12 km/h or more | A flip adds 18 km/h; measured 20 for a wavedash | RocketSim, [SpeedFlipple](https://speedflipple.com/learn/wavedash) |
| Wavedash: flip to landing | under 120 ms | Estimate | |
| Flip reset: wheels | 3 or more | Official, from patch 2.66 (read in news coverage) | [Strafe](https://www.strafe.com/news/read/rocket-league-patch-v2-66-visible-mmr-flip-reset-indicator-and-all-key-changes/) |
| Flip reset: timing, chase and flip advice | | Simulated from RocketSim's gravity, flip, boost and turning speed; limits are estimates | RocketSim |
| 45 flick: turn | 25-65 degrees | Guide says about 45 | [RL Reps](https://rlreps.net/course/flicks/45-degree-flick), [LearnRL](https://learnrl.com/mechanics/45-degree-flick) |
| 45 flick: ball speed | 90 km/h or more | Guide | RL Reps |
| 90 flick: turn | 70-110 degrees | Guide says about 90 | [LearnRL](https://learnrl.com/mechanics/90-degree-flick) |
| 180 flick: turn | 155 degrees or more | Guide says about 180 | [LearnRL](https://learnrl.com/mechanics/180-flick) |
| Musty: nose down | 90 degrees or more | Guides say past straight down. Own tries: below 90, 2 of 18 hit the ball | [LearnRL](https://learnrl.com/mechanics/musty-flick), [GamePress United](https://www.gamepressunited.com/rocket-league-blog/musty-flick-tutorial/) |
| Musty: ball position | 78-100 cm ahead | Guides say the front of the car. Own tries: hit 24 of 29 here, 42 of 88 further back | LearnRL |
| 45, 90, 180: ball position | see `SETUP` in `flights.py` | Guides only use words such as "slightly forward on the hood"; the centimetres are estimates | LearnRL, [Dignitas](https://dignitas.gg/articles/how-to-master-the-45-degree-flick) |
| 90, 180, musty: power | +30 km/h or more | Estimate | |

SpeedFlipple's figures were measured in its own copy of the game's physics, not in Rocket
League. Second limits, the ones that give "Close" instead of "Miss", are estimates throughout.
