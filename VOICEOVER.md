# Linesight: voiceover for a 2-minute screen recording

Timed to the demo replay in **Replay** mode (presenter mode on). Video time on the left; the replay starts when you
press **Run storm** at 0:10. About 290 words in total, at a calm pace (around 150 words a minute). Plain spoken English.

Before recording: start the server (`scripts/dev.sh`), open http://127.0.0.1:8000, full screen, Replay selected.
Use **Pause** (or **P**) if you need a breath; the story clock and the narration stay in step because the replay pauses on the
server. **Space** = Step: jump to the next phase if you are ahead of the replay. Presenter mode needs no other clicks until
**Approve**: captions, tabs, the knock-on path (held ~8 s) and the legend (open for the first ~20 s) all run by themselves.

| Video | Replay | On screen | Say |
|---|---|---|---|
| 0:00 | (before) | Linesight title screen: the network map, idle | "This is Linesight, by RealityUAV. We build the drones that inspect power lines. Linesight is the control room where AI agents do the operational work, and a person stays in charge." |
| 0:10 | 0 s | Press **Run storm**. The storm appears in the south-west | "A storm is forecast to cross a distribution network overnight. The network here is fictional, but built like a real one: about three thousand line sections, from the grid down to customers." |
| 0:14 | 3 s | Watch agent; spans light up as the front passes | "The Watch agent reads the storm's track and finds the overhead lines in its path. About half of them." |
| 0:21 | 10 s | Risk agent working; Cypher chips in the feed | "The Risk agent is the heart of it. It walks the graph in TuringDB, from each line to the substations and customers behind it, including people on the Priority Services Register, and puts a price on the exposure." |
| 0:33 | 22 s | Top risk with its knock-on path; Act now tags | "Every risk comes with the path that justifies it. And where a known defect is already in alarm, it says act now, storm or no storm." |
| 0:42 | 31 s | Mission: hubs appear, drones take off | "The Mission agent plans drone sorties to the riskiest lines, within each aircraft's battery budget, and picks a sensor for every line, with a reason." |
| 0:50 | 39 s | Drones reach their spans; each finding pops up on arrival (~44–51 s): damage, vegetation, clear | "The drones report back: damage here, a tree in the line there, all clear elsewhere." |
| 1:02 | 51 s | Restore: switches close, feeders relight | "The Restore agent finds back-feed routes through normally-open points, and checks the receiving substation has the headroom." |
| 1:12 | 61 s | Dispatch: crews and generators move out | "Dispatch sends the nearest crews, checks spare parts, and moves mobile generators to vulnerable customers." |
| 1:29 | 78 s | **Choose a plan**: the two plans side by side | "Now it's your call. Two plans, each on its own branch of the graph. One protects vulnerable customers first. The other gets the most people back soonest." |
| 1:39 | ~88 s | Click **Approve** (and confirm) on one plan | "I'll approve this one. It merges into the graph, and the other is discarded." |
| 1:46 | ~95 s | Audit tab | "Every action is on the record: which agent did it, why, and who approved it." |
| 1:52 | (after) | Hold on the map, or the Linesight title | "Linesight. Your agents do the work. You stay in charge." |

Optional voice cues (header **Voice** toggle, off by default; Chrome only, uses the browser's own speech recognition)

When Voice is on, saying one of these phrases moves the replay into that phase if it isn't there yet (one phase per
cue, never backwards; Space still works). They are the opening words of each line above, so reading the script is enough.

| Phase | Cue phrases |
|---|---|
| Watch | "the Watch agent", "reads the storm's track", "overhead lines in its path" |
| Risk | "the Risk agent", "heart of it", "walks the graph" |
| Top risk | "every risk comes with", "the path that justifies it", "already in alarm" |
| Mission | "the Mission agent", "plans drone sorties", "battery budget" |
| Findings | "the drones report back", "report back", "a tree in the line" |
| Restore | "the Restore agent", "back-feed routes" |
| Dispatch | "Dispatch sends", "the nearest crews", "spare parts" |
| Plans | "now it's your call", "your call", "own branch of the graph" |

Voice was tested with a simulated recogniser only; test it once with your microphone before relying on it.

Notes for the presenter

- Aircraft figures in the app are generic placeholders, and PSR counts marked "est." are scaled from a 1-in-70
  sample. Don't quote them as real performance.
- If asked "what do the agents add over the formula?": they choose what to verify, check the top items against the graph,
  order the plans by your objective, and write the reasons a controller can audit. Eval shows the agents surface all
  four hidden problems in the data without being told what they are; be straight that the no-LLM baseline scores 4/4
  too, so the agents' value is the verification, the act-now calls and the explanations, not the count.
