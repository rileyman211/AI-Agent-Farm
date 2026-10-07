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

## One-click first batch

After pulling current main, this launcher starts or reuses the supported local Ollama ULTRON runtime and queues exactly one 7-video owned-media batch:

`ULTRON_SHORT_VIDEO_FIRST_BATCH_WINDOWS.bat`

Safety behavior:
- if a short-video batch is already QUEUED, STARTING, RUNNING, WAITING_HUMAN, or PAUSED, the launcher reuses it instead of creating another job;
- if ULTRON is down on Windows, it starts `launch_local_ollama_farm_windows.ps1` hidden and waits for `/api/health`;
- it confirms the `short_video_media_farm` pack exists and is enabled before enqueueing;
- it writes `data\short_video\first_batch_launch.json` with the real queued job ID;
- it never approves, uploads, publishes, spends, accepts platform terms, or fabricates a completed render.

The batch will research the seed hypotheses, build the production packet, run WATCHDOG QA, and stop at the normal Commander approval gate.

## Automatic WATCHDOG-approved review bundles

When a \`short_video_media_farm\` mission reaches \`AWAITING_APPROVAL\` with host quality \`PASS\`, ULTRON now starts a background local render automatically. The automation queue stays responsive while FFmpeg renders.

Review batches are written to:

\`data\short_video_reviews\<mission_id>\`

Each video folder contains:
- the rendered \`.mp4\`;
- timed \`captions.srt\`;
- \`platform_caption_packet.md\`;
- \`destinations.json\` for YouTube Shorts, TikTok, Instagram Reels, and Facebook Reels;
- \`review.json\` with duration, narration mode, and truth-boundary status.

The batch root contains \`README.md\` and host-owned \`review_receipt.json\`.

Commander approval is blocked until the review receipt is \`READY_FOR_REVIEW\`. A render problem leaves the mission at \`AWAITING_APPROVAL\` with review status \`BLOCKED\`; it never converts the mission into a fake completion or a publish action.

On Windows, narration mode defaults to \`auto\`: ULTRON tries the built-in Windows SAPI voice and falls back to a silent review MP4 if SAPI is unavailable. Set \`ULTRON_SHORT_VIDEO_NARRATION=none\` to force silent review renders or \`windows-sapi\` to explicitly request Windows narration.

Publishing remains a separate human-gated action. A rendered review asset is not evidence of upload, views, monetization, payout, or bank arrival.

