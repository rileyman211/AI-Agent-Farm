# ULTRON Short-Video Publishing + Feedback Bridge

This is the local handoff between rendered review videos and the next evidence-informed content batch.

## Automated flow

1. Reads rendered review batches under data\short_video_reviews\<mission_id>\.
2. Requires individual video approval.
3. Immediately prepares selected platform upload folders under data\short_video_uploads\<mission_id>\<video_id>\<platform>\.
4. Records an exact public URL only after the operator confirms the post is truly public.
5. Records non-overlapping observed analytics intervals.
6. Builds an evidence-bounded feedback brief.
7. Once at least two videos have observed metrics and at least 20 combined observed views, queues exactly one performance-informed batch #2 for that source mission.
8. Batch #2 still does fresh research and stops at the normal review/approval gates.

It never uploads, publishes, logs into a social account, accepts platform terms, spends money, or treats a reported URL/metric as independently verified.

## Platform package contents

Each selected platform folder contains the approved MP4, captions.srt, platform_caption_packet.md, and upload_manifest.json. The manifest is READY_FOR_MANUAL_UPLOAD and external_publish_authorized=false.

## Local API

GET /api/short-video/publishing — current desk state.
POST /api/short-video/approve — approve one rendered video and automatically create selected platform packages. confirm must be APPROVE VIDEO FOR MANUAL UPLOAD.
POST /api/short-video/publication — record a truly public platform URL with timezone-aware published_at and confirmed_public=true.
POST /api/short-video/metrics — record observed, completed, non-overlapping analytics intervals with confirmed_observed=true and an evidence note.
POST /api/short-video/feedback — rebuild the evidence feedback brief.
POST /api/short-video/next-batch — manual fallback; confirm must be QUEUE NEXT VIDEO BATCH.

Normally the next-batch endpoint is unnecessary: the metrics ledger automatically queues one next batch once the minimum evidence rule is met.

## Windows desk

After ULTRON is running, run:

    ULTRON_SHORT_VIDEO_PUBLISH_DESK_WINDOWS.bat

With no arguments it prints review batches, approvals, prepared packages, reported posts, observed metrics, feedback state, and next-batch jobs.

Examples:

    ULTRON_SHORT_VIDEO_PUBLISH_DESK_WINDOWS.bat approve <mission_id> <video_id>

    ULTRON_SHORT_VIDEO_PUBLISH_DESK_WINDOWS.bat report <mission_id> <video_id> youtube_shorts https://youtube.com/shorts/... 2026-10-07T23:00:00-04:00

    ULTRON_SHORT_VIDEO_PUBLISH_DESK_WINDOWS.bat metrics <publication_id> 2026-10-08T00:00:00-04:00 2026-10-08T12:00:00-04:00 --views 500 --likes 25 --comments 5 --shares 3 --completion-rate-percent 62 --evidence "Observed in platform analytics"

## Anti-spam learning rule

A performance-informed next batch requires at least 2 distinct videos with observed metrics, at least 2 metric intervals, and at least 20 combined observed views.

The next batch is idempotent per source mission, so repeated metric updates cannot create duplicate batch-2 jobs. Performance feedback is bounded iteration evidence only: preserve the coherent channel promise, test hooks/pacing/framing/CTA, do not copy old scripts, do not jump to unrelated viral niches, do not automatically increase posting volume, and do not infer causation from a small sample.

Truth boundary: prepared != uploaded != public != viewed != sold != paid out.
