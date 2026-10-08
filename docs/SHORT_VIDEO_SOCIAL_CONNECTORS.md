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

## Credential lifecycle and unattended reconciliation

ULTRON now manages token health separately from publish receipts.

For YouTube, provide the OAuth refresh token and client ID from an authorization flow that requested offline access. A client secret may also be stored when the OAuth client type uses one. When the access-token expiry is known and is within 15 minutes, ULTRON refreshes it before making the next API call. Refreshed access tokens remain in the Windows user environment and are never copied into SQLite or Git.

For TikTok, provide the Content Posting access token, refresh token, client key, client secret, and expiry values from the OAuth response. ULTRON refreshes a due access token using the TikTok OAuth token endpoint and replaces the stored refresh token if TikTok rotates it.

Instagram/Facebook credentials are monitored for expiry when expiry metadata is supplied. They are deliberately not silently refreshed by this layer; an expiring or expired Meta token becomes a REAUTH_REQUIRED-style blocker instead of failing part-way through a media publish.

The runtime also starts a bounded social supervisor. It may:
- refresh due YouTube/TikTok credentials;
- poll receipts already in SUBMITTED_PROCESSING or API_ACCEPTED;
- turn a processing receipt into PUBLISHED_CONFIRMED when the platform supplies final proof;
- pass a confirmed public URL into the existing performance ledger.

It may not:
- create a new publish plan;
- approve a plan;
- dispatch a new upload;
- retry FAILED or UNCERTAIN uploads.

Default cadence:
- supervisor tick: 60 seconds;
- pending-receipt minimum age before another status check: 45 seconds.

Optional local overrides:
- ULTRON_SOCIAL_SUPERVISOR_SECONDS
- ULTRON_SOCIAL_RECONCILE_MIN_AGE_SECONDS

One-shot maintenance check:

    ULTRON_SHORT_VIDEO_SOCIAL_WINDOWS.bat reconcile

The status command shows connector credential health and supervisor state without exposing credential values.

### Additional local credential fields

YouTube auto-refresh can use:
- ULTRON_YOUTUBE_REFRESH_TOKEN
- ULTRON_YOUTUBE_CLIENT_ID
- ULTRON_YOUTUBE_CLIENT_SECRET (only when applicable)
- ULTRON_YOUTUBE_ACCESS_TOKEN_EXPIRES_AT

TikTok auto-refresh can use:
- ULTRON_TIKTOK_REFRESH_TOKEN
- ULTRON_TIKTOK_CLIENT_KEY
- ULTRON_TIKTOK_CLIENT_SECRET
- ULTRON_TIKTOK_ACCESS_TOKEN_EXPIRES_AT
- ULTRON_TIKTOK_REFRESH_TOKEN_EXPIRES_AT

Meta expiry monitoring can use:
- ULTRON_INSTAGRAM_ACCESS_TOKEN_EXPIRES_AT
- ULTRON_FACEBOOK_PAGE_ACCESS_TOKEN_EXPIRES_AT

The Windows setup helper asks for expiry durations from the platform OAuth response when available and converts them to UTC expiration timestamps locally.
## One-click browser OAuth bootstrap

For YouTube and TikTok, ULTRON can obtain the initial access/refresh token bundle through the system browser instead of requiring manual short-lived access-token entry.

Run:

    ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat

Status only:

    ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat status

Authorize YouTube:

    ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat authorize youtube_shorts

Authorize TikTok:

    ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat authorize tiktok

The helper stores client credentials/tokens only in the Windows user environment, opens the official authorization page, binds a callback listener only to 127.0.0.1 on a random local port, validates OAuth state, uses PKCE, exchanges the code locally, checks required scopes, and records expiration metadata for the background credential supervisor. Token and client-secret values are never printed.

Re-authorization is refused when a refresh token is already stored unless --force is supplied. Use --force only for an intentional re-authorization after revocation, scope changes, or an invalid refresh credential.

### YouTube developer-app setup

1. Create/select a Google Cloud project.
2. Enable YouTube Data API v3.
3. Configure the OAuth consent screen for the project/account.
4. Create an OAuth client for a Desktop app.
5. Run the ULTRON OAuth command and enter the Desktop client ID when prompted. The client-secret prompt is optional for client types that do not use one.

ULTRON requests the YouTube scopes needed by this lane:
- https://www.googleapis.com/auth/youtube.upload
- https://www.googleapis.com/auth/youtube.readonly

The authorization request uses loopback redirect, PKCE, and offline access so the farm can later refresh the token unattended. Google's separate API-project verification/audit rules still apply; ULTRON does not mark non-private YouTube posting as audited automatically.

### TikTok developer-app setup

1. Create/select the app in TikTok for Developers.
2. Configure Desktop Login Kit.
3. Add Content Posting API access and obtain approval for the video.publish scope.
4. Register this Desktop redirect pattern in the TikTok app:

    http://127.0.0.1:*/callback/

5. Run the ULTRON OAuth command and enter the client key plus hidden client secret when prompted.
6. Approve the requested video.publish scope in the browser.

TikTok Desktop Login Kit uses a loopback redirect and PKCE. The returned token bundle supplies the access token, refresh token, and expiration metadata that ULTRON's credential supervisor maintains. TikTok's Direct Post audit remains a separate external gate for public posting; OAuth success alone does not set direct_post_audited.

### Meta connectors

Instagram and Facebook remain on the existing local credential setup path because production publishing also depends on the specific Meta app, professional Instagram account/Page relationship, permissions, and Page/Instagram IDs. The connector layer fails closed and reports re-authorization when supplied Meta expiry metadata says a token is expiring or expired.
### Marking platform public-post review complete

OAuth authorization and platform app audit are separate gates. After the platform actually approves public posting for the app/client, set the ULTRON audit gate without re-entering any token:

    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat audit youtube_shorts

or:

    ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat audit tiktok

The helper asks for explicit confirmation and updates only the corresponding Windows user-environment audit flag. It does not read, replace, or print access/refresh tokens.
