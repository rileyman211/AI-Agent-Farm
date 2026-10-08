from __future__ import annotations

# Packs whose local work should not be silently destroyed by stale/concurrent
# controllers. Cancellation remains available through the HTTP control surface,
# but it must be explicitly destructive (force=true).
PROTECTED_CANCEL_PACKS = frozenset({
    'passive_income_factory',
    'passive_distribution_prep',
    'content_affiliate_pilot',
    'active_cash_buyer_scout',
    'direct_employer_application_pack',
})

# Backward-compatible alias for older imports/tests.
PROTECTED_PASSIVE_PACKS = PROTECTED_CANCEL_PACKS


def protected_cancel_requires_force(pack_id: str | None) -> bool:
    return str(pack_id or '').strip() in PROTECTED_CANCEL_PACKS


PROTECTED_HOURLY_SCHEDULE_PACKS = frozenset({
    'active_cash_buyer_scout',
})


def protected_schedule_pause_requires_force(
    pack_id: str | None,
    interval_minutes: int | None = None,
) -> bool:
    if str(pack_id or '').strip() not in PROTECTED_HOURLY_SCHEDULE_PACKS:
        return False
    try:
        interval = int(interval_minutes or 0)
    except Exception:
        interval = 0
    return interval > 0 and interval <= 60
