# ULTRON Short-Video Social Connectors

## Purpose

This layer moves a platform upload package from READY_FOR_MANUAL_UPLOAD into a separately planned and separately approved platform publish action. It records exact connector receipts and never treats planning, dispatch, or API acceptance as public publication.

## Safety model

- All four connectors ship disabled.
- Tokens, page/user IDs, and Meta Graph version are read from environment variables only.
- No secret value is written to GitHub, SQLite receipts, or status output.
- A publish plan is hash-bound to both the upload manifest and connector configuration.
- Changing the package or connector invalidates the plan and requires a new plan.
- Execution requires the exact confirmation string: PUBLISH THIS APPROVED VIDEO.
- Dispatch is durably marked STARTED before network I/O.
- STARTED on restart becomes UNCERTAIN and is never automatically replayed.
- A connector response may be SUBMITTED_PROCESSING or API_ACCEPTED; only a platform status/permalink result becomes PUBLISHED_CONFIRMED.
- Connector-confirmed public URLs are automatically written into the existing short-video publication/performance ledger.

## Connector requirements

### YouTube Shorts

Environment:
- ULTRON_YOUTUBE_ACCESS_TOKEN

Config defaults to private uploads. Set public_upload_audited=true only after the Google/YouTube API project is eligible for non-private uploads. The connector uses the YouTube Data API resumable videos.insert flow, then videos.list to check upload/processing/privacy status.

### TikTok

Environment:
- ULTRON_TIKTOK_ACCESS_TOKEN

Config defaults to SELF_ONLY. PUBLIC_TO_EVERYONE is blocked until direct_post_audited=true. Before direct post, ULTRON queries current creator info and validates that the requested privacy option is actually available. AI-generated content can be labelled through is_aigc. ULTRON uploads the local MP4, stores publish_id, and uses the status endpoint until TikTok reports PUBLISH_COMPLETE or FAILED.

### Instagram Reels

Environment:
- ULTRON_INSTAGRAM_ACCESS_TOKEN
- ULTRON_INSTAGRAM_USER_ID
- ULTRON_META_GRAPH_VERSION

Instagram's Reel publishing flow fetches video from a public HTTPS URL. Configure allowed_video_url_hosts in config/social_connectors.json and provide source_url when planning the post. ULTRON creates the media container, waits for FINISHED, publishes it, then retrieves the permalink before claiming PUBLISHED_CONFIRMED.

### Facebook Reels

Environment:
- ULTRON_FACEBOOK_PAGE_ACCESS_TOKEN
- ULTRON_FACEBOOK_PAGE_ID
- ULTRON_META_GRAPH_VERSION

ULTRON starts the Page Reel upload session, uploads the local MP4 to the returned rupload URL, finishes with video_state=PUBLISHED after the separate approval, then checks the video object for status/permalink.

## Setup sequence

1. Complete each platform's developer-app/OAuth authorization outside ULTRON.
2. Put the resulting credential values in the Windows user environment, never in the repository.
3. For Meta, also set ULTRON_META_GRAPH_VERSION to the currently supported version you are using.
4. Edit config/social_connectors.json and enable only the connector(s) whose account authorization is actually complete.
5. For YouTube/TikTok public posting, set the corresponding audit flag true only when the platform project/client has actually cleared the required review.
6. Restart ULTRON so environment and connector config reload.


## Local credential setup helper

To avoid editing tracked JSON or pasting tokens into chat/GitHub, use:

    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat status

Then configure only the platform you have authorized:

    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure youtube_shorts
    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure tiktok
    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure instagram_reels
    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure facebook_reels

Token prompts are hidden. The helper writes values to the Windows user environment and enables the connector through environment overrides, so config/social_connectors.json can remain safely disabled in Git. Restart ULTRON after configuring a platform.

Environment enable overrides:
- ULTRON_SOCIAL_ENABLE_YOUTUBE
- ULTRON_SOCIAL_ENABLE_TIKTOK
- ULTRON_SOCIAL_ENABLE_INSTAGRAM
- ULTRON_SOCIAL_ENABLE_FACEBOOK

Audit overrides, set only after the platform project/client actually qualifies:
- ULTRON_YOUTUBE_PUBLIC_UPLOAD_AUDITED
- ULTRON_TIKTOK_DIRECT_POST_AUDITED

Instagram host allowlist override:
- ULTRON_INSTAGRAM_ALLOWED_VIDEO_HOSTS

## Windows desk

Run:

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat

With no arguments it shows connector readiness, missing environment variable names, plans, receipts, and any uncertain actions. It never displays token values.

Plan a publish:

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat plan <mission_id> <video_id> youtube_shorts --privacy private

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat plan <mission_id> <video_id> tiktok --privacy SELF_ONLY --ai-generated true

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat plan <mission_id> <video_id> instagram_reels --source-url https://YOUR-ALLOWLISTED-HOST/video.mp4

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat plan <mission_id> <video_id> facebook_reels

After reviewing the returned plan ID, execute the separately approved action:

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat approve <plan_id>

Refresh a processing/API-accepted action:

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat refresh <plan_id>

## Receipt states

- AWAITING_PUBLISH_APPROVAL: plan exists; no network publish action has been approved.
- STARTED: durable marker written before network dispatch.
- SUBMITTED_PROCESSING: platform accepted media but processing/moderation is not final.
- API_ACCEPTED: a platform publish step was accepted but public visibility is not yet proven.
- UPLOADED_PRIVATE: YouTube confirms processing but the actual privacy is private.
- PUBLISHED_CONFIRMED_PRIVATE: TikTok confirms completion without a publicly available post ID.
- PUBLISHED_CONFIRMED: platform status/permalink proves publication; public URL is recorded when available.
- FAILED: platform reported a definite failure.
- UNCERTAIN: network/runtime interruption means replay could duplicate a post; manual reconciliation is required.

Truth boundary: plan != approval != dispatch != API acceptance != processing complete != public publication != view != sale != payout.
