"""Benchmark one synthetic board refresh, excluding UI, disk and data acquisition."""
import platform
import statistics
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from board_engine import evaluate_tick, add_events, emergence_candidates


def fixture(size):
    group = {'title': 'Benchmark', 'scope': 'fixture',
             'nodes': [{'id': 'st', 'kind': 'exclude_st', 'params': {}},
                       {'id': 'value', 'kind': 'turnover', 'params': {'min_yi': 1}}]}
    return [(group, {'ticker': f'SIM{i:05}.SZ', 'name': f'Fixture {i}'}, {'time': '2026-03-10 10:15:00',
            'price': 20., 'amount': (99 + 5*(i%2))*1e6, 'volume': 100000,
            'tradeStatus':'交易'}) for i in range(size)]


def refresh(batch):
    rows = [evaluate_tick(g, s, q, [], False, '2026-03-10') for g, s, q in batch]
    hits = {}
    add_events(hits, emergence_candidates(rows, demo=True))
    assert len(hits) == len(batch)//2


if __name__ == '__main__':
    print(platform.system(), platform.release(), platform.machine(), platform.python_version())
    print('Symbols | median ms (9 runs) | peak Python MiB (separate run)')
    for size in (100, 1000, 5000):
        batch = fixture(size)
        refresh(batch)
        times = []
        for _ in range(9):
            start = perf_counter()
            refresh(batch)
            times.append(1000*(perf_counter()-start))
        tracemalloc.start()
        refresh(batch)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        print(f'{size:7} | {statistics.median(times):7.2f} | {peak/2**20:.2f}')
