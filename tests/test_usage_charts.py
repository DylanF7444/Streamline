"""Complete and bounded chart distributions, with local category overrides."""

from personal_hub.screen_time.charts import usage_slices
from personal_hub.screen_time.contracts import AppRule


def test_chart_remainder_accounts_for_all_time_and_orders_ties():
    totals = {f"app-{index:02}.exe": 60 for index in reversed(range(20))}
    slices = usage_slices(totals, {})
    assert len(slices) == 8
    assert slices[0].label == "app-00.exe"
    assert slices[6].label == "app-06.exe"
    assert slices[-1].remainder and slices[-1].seconds == 13 * 60
    assert sum(item.seconds for item in slices) == sum(totals.values())


def test_categories_group_full_history_before_truncation_and_keep_exact_overrides():
    totals = {f"app-{i}.exe": 60 for i in range(20)} | {"code.exe": 120}
    rules = {app: AppRule(category="Research") for app in totals if app != "code.exe"}
    slices = usage_slices(totals, rules, by_category=True)
    assert [(item.label, item.seconds) for item in slices] == [
        ("Research", 1200),
        ("Development", 120),
    ]
    assert not any(item.remainder for item in slices)
    sites = usage_slices(
        {"github.com": 100, "docs.github.com": 60, "youtube.com": 50},
        {"github.com": AppRule(category="Uncategorized")},
        website=True,
        by_category=True,
    )
    assert {item.label: item.seconds for item in sites} == {
        "Uncategorized": 100,
        "Development": 60,
        "Entertainment": 50,
    }


def test_aliases_remain_distinct_and_unknowns_are_uncategorized():
    rules = {app: AppRule(name="Same name") for app in ("one.exe", "two.exe")}
    slices = usage_slices({"one.exe": 60, "two.exe": 30}, rules)
    assert len(slices) == 2
    assert slices[0].label == "Same name (one.exe)"
    assert slices[1].label == "Same name (two.exe)"
    assert usage_slices({"one.exe": 60, "two.exe": 30}, rules, by_category=True)[0].seconds == 90


def test_empty_zero_and_single_item_chart():
    assert not usage_slices({}, {})
    assert not usage_slices({"zero.exe": 0}, {})
    (only,) = usage_slices({"code.exe": 3600}, {})
    assert only.seconds == 3600 and not only.remainder


def test_eight_items_fit_without_remainder_and_real_other_category_is_preserved():
    rules = {
        str(i): AppRule(category="Other (remaining items)" if i == 0 else str(i)) for i in range(9)
    }
    slices = usage_slices({str(i): 60 for i in range(8)}, rules, by_category=True)
    assert len(slices) == 8 and not any(item.remainder for item in slices)
    slices = usage_slices({str(i): 60 for i in range(9)}, rules, by_category=True)
    assert sum(item.seconds for item in slices) == 540
