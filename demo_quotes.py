"""Deterministic, in-memory OHLC fixtures for the one-session portfolio demo."""
from datetime import date, datetime, timedelta
from functools import lru_cache
from random import Random

DEMO_OPEN = datetime(2026, 3, 10, 9, 30)
FRAME_MINUTES = range(0, 180, 5)


def demo_time(minute):
    return DEMO_OPEN + timedelta(minutes=minute if minute < 120 else minute + 90)


def candle(stamp, opening, moves, spread, volume):
    path = [opening]
    for shock in moves:
        path.append(path[-1] * (1 + spread * shock))
    return dict(date=stamp, open=round(opening, 2), high=round(max(path), 2),
                low=round(min(path), 2), close=round(path[-1], 2), volume=volume)


@lru_cache(maxsize=96)
def prior_days(number):
    rng = Random(41000 + number)
    day, price = date(2026, 1, 5), 12 + number * .22
    rows = []
    while day < DEMO_OPEN.date():
        if day.weekday() < 5 and not date(2026, 2, 15) <= day <= date(2026, 2, 23):
            opening = price * (1 + rng.gauss(0, .004))
            moves = [rng.gauss(0, 1) for _ in range(14)]
            row = candle(day.isoformat(), opening, moves, .004,
                         int((5_500_000 + number * 80_000) * rng.uniform(.65, 1.65)))
            rows.append(row)
            price = row['close']
        day += timedelta(days=1)
    return tuple(rows)


@lru_cache(maxsize=96)
def minutes(number):
    rng = Random(72000 + number)
    price = prior_days(number)[-1]['close'] * (1 + rng.gauss(0, .005))
    rows = []
    for i in range(FRAME_MINUTES[-1] + 1):
        # Preserve the board's documented cumulative turnover at each observation.
        turnover = (number + 10 if i == 0 else 1) * 1_000_000
        row = candle(demo_time(i).isoformat(sep=' '), price,
                     (rng.gauss(0, 1) for _ in range(6)), .00065 if i < 25 else .0004, 0)
        typical = (row['open'] + row['close'] + row['high'] + row['low']) / 4
        row['volume'] = round(turnover / typical)
        row['total_volume'] = row['volume'] + (rows[-1]['total_volume'] if rows else 0)
        rows.append(row)
        price = row['close']
    return tuple(rows)


def demo_quote(number, minute):
    bar = minutes(number)[minute]
    reference = prior_days(number)[-1]['close']
    return dict(time=bar['date'], price=bar['close'], change=(bar['close'] / reference - 1) * 100,
                amount=(minute + number + 10) * 1_000_000, volume=bar['total_volume'], tradeStatus='交易')


def demo_chart(ticker, asof):
    stamp = datetime.fromisoformat(asof)
    if stamp.date() != DEMO_OPEN.date():
        raise ValueError("Only the demo session is available")
    number = int(ticker[3:7])
    prior = list(prior_days(number))
    bars = [b for b in minutes(number) if b['date'] <= stamp.isoformat(sep=' ')]
    today = [dict(date=stamp.date().isoformat(), open=bars[0]['open'], close=bars[-1]['close'],
                  high=max(b['high'] for b in bars), low=min(b['low'] for b in bars),
                  volume=bars[-1]['total_volume'])] if bars else []
    return dict(asof=asof, prior=prior, daily=prior + today, minute=bars)
