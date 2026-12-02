"""Deterministic, in-memory examples. Values are not market observations."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
import math
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    industry: str
    concept: str


INSTRUMENTS = (
    Instrument('DEMO-A', 'Example A', 'Technology', 'Infrastructure'),
    Instrument('DEMO-B', 'Example B', 'Technology', 'Software'),
    Instrument('DEMO-C', 'Example C', 'Industrials', 'Automation'),
    Instrument('DEMO-D', 'Example D', 'Industrials', 'Transport'),
    Instrument('DEMO-E', 'Example E', 'Healthcare', 'Devices'),
    Instrument('DEMO-F', 'Example F', 'Healthcare', 'Research'),
)


@lru_cache(maxsize=2)
def demo_times(market):
    """Example sessions only: no exchange calendar or real-time eligibility."""
    if market == 'US':
        zone = ZoneInfo('America/New_York')
        starts = ((9, 30, 180),)
    elif market == 'CN':
        zone = ZoneInfo('Asia/Shanghai')
        starts = ((9, 30, 120), (13, 0, 60))
    else:
        raise ValueError('unknown market')
    return tuple(datetime(2026, 3, 10, h, m, tzinfo=zone) + timedelta(minutes=i)
                 for h, m, length in starts for i in range(length))


def frame(market, minute):
    times = demo_times(market)
    if not 0 <= minute < len(times):
        raise IndexError('minute outside demo')
    # Quotes appear in bounded batches; metadata follows the first quote.
    first_seen = [0, 0, 1, 1, 2, 2]
    rows = []
    for i, instrument in enumerate(INSTRUMENTS):
        if minute < first_seen[i]:
            continue
        change = round((math.sin((minute + i * 9) / 27) * .8 + (minute / 180) * ((i % 3) - 1) * .65), 2)
        base = 30 + i * 12
        rows.append({'symbol': instrument.symbol, 'name': instrument.name, 'industry': instrument.industry,
                     'concept': instrument.concept if minute >= first_seen[i] + 3 else None,
                     'price': round(base * (1 + change / 100), 2), 'change': change,
                     'updated': times[minute], 'simulated': True})
    return rows
