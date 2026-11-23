"""Read-only signal-episode view for the active-signals API.

Raw ``signals`` rows stay one per scan day. This module collapses the rows
that are currently OPEN into one episode per ticker for display only. It
never writes to the database and does not affect scanner logging, thresholds,
or model training.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


# ponytail: group all OPEN rows per ticker. Replace with episode_id once the
# post-canary write path lands; legacy stale dual-open episodes would merge.
ACTIVE_EPISODES_SQL = """
WITH ranked AS (
    SELECT
        s.id,
        s.ticker,
        s.signal_date,
        s.entry_price,
        s.tp_price,
        s.sl_price,
        s.status,
        s.days_held,
        s.features_snapshot,
        s.episode_id,
        ROW_NUMBER() OVER (
            PARTITION BY COALESCE(s.episode_id, s.ticker)
            ORDER BY s.signal_date ASC, s.id ASC
        ) AS episode_first_rank,
        ROW_NUMBER() OVER (
            PARTITION BY COALESCE(s.episode_id, s.ticker)
            ORDER BY s.signal_date DESC, s.id DESC
        ) AS episode_last_rank,
        COUNT(*) OVER (PARTITION BY COALESCE(s.episode_id, s.ticker)) AS confirmation_count
    FROM signals s
    WHERE s.status = 'OPEN'
),
episodes AS (
    SELECT
        f.id,
        f.ticker,
        f.signal_date,
        f.entry_price,
        f.tp_price,
        f.sl_price,
        f.status,
        f.days_held,
        f.features_snapshot,
        f.confirmation_count,
        f.episode_id,
        l.id AS latest_signal_id,
        l.signal_date AS latest_signal_date,
        l.features_snapshot AS latest_features_snapshot
    FROM ranked f
    JOIN ranked l
      ON COALESCE(l.episode_id, l.ticker) = COALESCE(f.episode_id, f.ticker)
     AND l.episode_last_rank = 1
    WHERE f.episode_first_rank = 1
)
SELECT
    e.id,
    e.ticker,
    e.signal_date,
    e.entry_price,
    e.tp_price,
    e.sl_price,
    e.status,
    e.days_held,
    e.features_snapshot,
    e.episode_id,
    e.latest_signal_id,
    e.latest_signal_date,
    e.confirmation_count,
    f.company_name,
    f.group_name,
    COALESCE(
        a.composite_score,
        (e.latest_features_snapshot->>'composite_score')::numeric,
        (e.features_snapshot->>'composite_score')::numeric,
        0
    ) AS real_composite_score,
    COALESCE(a.features_snapshot, e.latest_features_snapshot) AS daily_features
FROM episodes e
LEFT JOIN (
    SELECT t.ticker,
           t.name AS company_name,
           COALESCE(cg.groups, t.sector) AS group_name
    FROM tickers t
    LEFT JOIN (
        SELECT ticker, STRING_AGG(DISTINCT group_name, ' / ' ORDER BY group_name) AS groups
        FROM ownership_staging.v_conglomerate_members
        GROUP BY ticker
    ) cg ON cg.ticker = t.ticker
) f ON e.ticker = f.ticker
LEFT JOIN analytics_daily_signals a
  ON a.ticker = e.ticker
 AND a.date = e.latest_signal_date
ORDER BY e.latest_signal_date DESC, real_composite_score DESC, e.ticker ASC
LIMIT :limit
"""


def fetch_active_episodes(db: Session, limit: int):
    """Return one currently-OPEN episode per ticker, without mutating raw rows."""
    return db.execute(text(ACTIVE_EPISODES_SQL), {"limit": limit}).fetchall()
