"""Complete, bounded usage distributions for local overview charts."""

from collections.abc import Mapping
from dataclasses import dataclass

from personal_hub.screen_time.categories import usage_label
from personal_hub.screen_time.contracts import AppRule


@dataclass(frozen=True)
class UsageSlice:
    label: str
    seconds: int
    remainder: bool = False
    identity: str = ""  # The app or hostname; empty for a category or the remainder.


def usage_slices(
    totals: Mapping[str, int],
    rules: Mapping[str, AppRule],
    *,
    website: bool = False,
    by_category: bool = False,
) -> tuple[UsageSlice, ...]:
    """Keep all time, grouping before selecting up to eight displayed segments."""
    grouped = {}
    labels = {}
    for identity, seconds in totals.items():
        if seconds <= 0:
            continue
        name, category = usage_label(identity, rules, website=website)
        key = category if by_category else identity
        labels[key] = (
            category if by_category else (identity if name == identity else f"{name} ({identity})")
        )
        grouped[key] = grouped.get(key, 0) + seconds
    ordered = sorted(grouped, key=lambda key: (-grouped[key], labels[key].casefold(), key))
    slices = [
        UsageSlice(labels[key], grouped[key], identity="" if by_category else key)
        for key in ordered
    ]
    if len(slices) > 8:
        slices = [
            *slices[:7],
            UsageSlice("Other (remaining items)", sum(item.seconds for item in slices[7:]), True),
        ]
    return tuple(slices)
