# ULTRON Short-Video Renderer — Windows Setup

This lane is local-first and does not require a paid API.

## One-time setup

1. Pull current main with `ULTRON_GET_LATEST_WINDOWS.bat`.
2. Confirm Python works: `py -3 --version`.
3. Install FFmpeg if it is missing:
   `winget install --id Gyan.FFmpeg -e`
4. Close and reopen the terminal so PATH refreshes.
5. Confirm: `ffmpeg -version`.

Windows narration can use the built-in SAPI voice through `tools/short_video_sapi.ps1`; no paid TTS service is required.

## Smoke test

Validate the example:
`ULTRON_SHORT_VIDEO_RENDER_WINDOWS.bat config\short_video_render_example.json validate`

Build the scene cards and FFmpeg plan without creating an MP4:
`ULTRON_SHORT_VIDEO_RENDER_WINDOWS.bat config\short_video_render_example.json materialize`

Create a silent MP4:
`ULTRON_SHORT_VIDEO_RENDER_WINDOWS.bat config\short_video_render_example.json render none`

Create a narrated MP4 using Windows built-in speech:
`ULTRON_SHORT_VIDEO_RENDER_WINDOWS.bat config\short_video_render_example.json render windows-sapi`

Outputs are written under `data\short_video_renders\<video_id>\`.

## Farm handoff

The `short_video_media_farm` workflow now emits `output/render_manifest.json` in renderer schema version 1. After the artifact passes WATCHDOG and Commander approval, copy or point the renderer at that manifest.

The renderer only creates local assets. It does not upload, publish, create social accounts, accept platform terms, spend money, or claim monetization.

## Quality upgrade path

The first renderer intentionally proves the end-to-end local pipeline with clean scene cards and optional built-in narration. Once a channel identity and preferred visual style are chosen, the same manifest can be extended with licensed/generated B-roll, screenshots, animations, captions, and a better local or approved voice model without changing the research/QA/monetization lane.
