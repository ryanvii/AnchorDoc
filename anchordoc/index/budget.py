"""Deterministic, endpoint-preserving selection for page and outline budgets."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")


def spread(items: Sequence[T], limit: int) -> list[T]:
    """Keep both endpoints when possible. A one-slot budget keeps the start."""
    if limit <= 0 or not items:
        return []
    if limit >= len(items):
        return list(items)
    if limit == 1:
        return [items[0]]
    return [items[round(i * (len(items) - 1) / (limit - 1))] for i in range(limit)]


def outline_pages(
    priorities: dict[int, tuple[int, int]],
    limit: int,
    *,
    costs: dict[int, int] | None = None,
    budget: int | None = None,
) -> list[int]:
    """Fill shallow levels first. Resample the last level under both caps."""
    groups = defaultdict(list)
    for page in sorted(priorities):
        groups[priorities[page]].append(page)
    kept = []
    for key in sorted(groups):
        pages = groups[key]
        slots = min(len(pages), limit - len(kept))
        while slots > 0:
            sample = spread(pages, slots)
            if costs is not None and budget is not None:
                cost = sum(costs[p] for p in sample)
                if cost > budget:
                    slots -= 1
                    continue
                budget -= cost
            kept.extend(sample)
            break
        if slots < len(pages) or len(kept) >= limit:
            break
    return sorted(kept)
