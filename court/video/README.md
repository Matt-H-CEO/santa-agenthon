# Video kit

The submission video is rehearsal 1, recorded on the real laptop. Captions name each 1Password tool where it is
used and the Grok Bot Clerk. `captions.tsv` is in demo order (edit the times after the recording).

```
python3 court/video/captions.py build rehearsal.mov elf.mp4              # captions.srt + PNGs + one ffmpeg command, then runs it
python3 court/video/captions.py command rehearsal.mov elf.mp4 --shift 2  # print the ffmpeg command only; recording starts 2 s late
python3 court/video/captions.py srt > captions.srt                       # YouTube subtitle track
```

- Needs the system `python3` with Pillow (this Mac's ffmpeg has no libass or drawtext, so captions are PNGs overlaid by ffmpeg). Captions are timed by the clock, not tied to the director's beat ids (`court/direct.py` STEPS): after the edit, re-time each row against the footage. The recording's width is probed with ffprobe (or pass `--width`).
- At most 8 rows. A caption must never describe something the video does not show: add an MCP-server or Watchtower row only if that moment is really on screen, and keep the total at 8.
- Captions state only what the footage must show: if rehearsal 1 runs on fake-op or a step fails, delete that caption from `captions.tsv` (rotation, the sandbox-free `op run` line, the 401) before burning.
- Check the result at each caption's time before uploading; tested on a synthetic 100 s clip only.

## Narration (Grok reads the captions)

- The video's voice-over is xAI text-to-speech, voice `ara` at speed 1.0, saying each caption's text and nothing else.
- Render once, one approval: `op run --environment <elf-mouth> -- .venv/bin/python court/video/narrate.py render --voice ara --speed 1.0`. It writes one mp3 per caption into `court/video/narration/` (gitignored) and prints each clip's spoken length against its slot (OVER means shorten the text, then render again). Re-check any time with `python3 court/video/narrate.py report`; it also flags STALE clips whose caption text changed.
- A caption row whose `who` column is KRAMPUS or THE MENSCH is not narrated: those characters keep their own voices and the narrator never talks over them. Clear the `who` cell to have a row narrated.
- `captions.py build` then places each clip at its caption's start and mixes it over the recording's own audio, in the same single ffmpeg command.
- Voice test before rehearsal 1: record 10 seconds with one Krampus line. If the recording has no voices, mux the Mouth's saved clips (`court_record/<run>/voice/`) at the beat times the same way.

## Layers on the uncut recording (no slides)

The spine is one uncut screen recording of the real `elf direct` run (rehearsal 1). `captions.py build` adds, all timed from the tsv files, so re-timing after the recording is one edit:
- **Captions** (`captions.tsv`, at most 8 rows, the hook inside the first 20 s).
- **Corner badge** (top right): the row's `tool` cell; blank when it is `-`.
- **Name cards** (top left): the row's `who` cell: KRAMPUS, THE MENSCH, SANTA or THE CLERK, each with its one-line description.
- **Cutaways** (`cutaways.tsv`, each 2 to 4 s, full frame): put your real captures in `court/video/cutaways/` (gitignored): the 1Password approval prompt, the SSH agent Activity tab, the Grok Bot chat line "Naughty list published...", the docket page on a phone. A cutaway whose file is missing is skipped with a warning; nothing is faked.
- **End card** (last 5 s): the docket QR (it encodes only the pages.grok.bot address), the repo link, and one "what surprised us" line that comes only from `court/video/endcard.txt` (you write it; without the file the line is left out).
- The timeline must stay under 2:00 including the end card (the build refuses otherwise).
- `python3 court/video/captions.py frames elf.mp4` writes one JPG per second of the finished video into `court/video/build/frames/`. Check every frame by eye before upload.
