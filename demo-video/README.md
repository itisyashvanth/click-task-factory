# Demo video

A product video (about 2½ minutes) for the Coding Task Factory, built with
[Remotion](https://www.remotion.dev) (React motion graphics): narration with subtitles,
kinetic text, UI cards and a soundtrack synthesized from the same timeline.

```bash
npm install
npm run render     # -> out/coding-task-factory-demo.mp4
npm run studio     # live preview with a timeline scrubber
```

* Every figure on screen comes from the factory's evidence files: `make_data.py` reads
  `validation/summary.json`, `validation/grader_audit.json` and the latest extend run, and
  writes `src/data.json`. Re-render after a new validation run to refresh the numbers.
* Narration: `script.json` holds every line. `build_timeline.js` speaks each line with
  **Kokoro**, an open-source neural TTS that runs locally (default voice `af_heart`; pick
  another with `TTS_VOICE=am_michael`). One-time setup:
  `python3.13 -m venv .tts && .tts/bin/pip install kokoro-onnx soundfile`, then put
  `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` from the kokoro-onnx GitHub release
  (`model-files-v1.0`) in `tts-models/`. Without Kokoro it falls back to the best macOS
  Premium voice, else a placeholder voice (and says so). It then
  cleans the clips and builds `src/timeline.json` from their lengths, so each stamp, card
  flip and pipeline step lands on the word that names it. To use a Premium voice: System
  Settings › Accessibility › Spoken Content › System voice › Manage Voices, download e.g.
  "Ava (Premium)", then `npm run render`. Pick a specific voice with `VOICE="Zoe (Premium)"`.
* `gen_audio.js` synthesizes `public/soundtrack.wav` (music bed and sound effects) from
  `src/timeline.json` and mixes the narration over it, ducking the music under the voice.
  There are no samples and no licensed music.
* Scenes: hook, why good tasks are scarce, the five faults of generated tasks, the factory,
  how it works, a real task up close, the grader attack we found and closed, a check for
  every fault, the output, the leaderboard, close. All in `src/Demo.tsx`.
* Remotion is free for individuals and companies of up to 3 people; larger companies need a
  company licence (see remotion.dev/license).
