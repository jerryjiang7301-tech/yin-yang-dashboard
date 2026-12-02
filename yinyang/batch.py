"""Bounded, incremental batch processing; no live-data provider is included."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass


@dataclass(frozen=True)
class BatchResult:
    index: int
    items: tuple
    values: object = None
    error: str | None = None


def completed_batches(items, fetch, *, batch_size=200, max_workers=3):
    """Yield completed batches without waiting for the slowest batch first.

    The caller is responsible for thread-safe UI dispatch, rate limits, and
    interpreting provider-specific errors. Failed batches are not treated as
    valid empty results.
    """
    if batch_size < 1 or max_workers < 1:
        raise ValueError('batch_size and max_workers must be positive')
    unique = tuple(dict.fromkeys(items))
    batches = [unique[i:i + batch_size] for i in range(0, len(unique), batch_size)]
    if not batches:
        return
    with ThreadPoolExecutor(max_workers=min(max_workers, len(batches))) as executor:
        pending = {executor.submit(fetch, batch): (i, batch) for i, batch in enumerate(batches)}
        for future in as_completed(pending):
            index, batch = pending[future]
            try:
                yield BatchResult(index, batch, values=future.result())
            except Exception as exc:
                yield BatchResult(index, batch, error=type(exc).__name__)
