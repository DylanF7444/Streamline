"""The shared preference allowlist, independent of controller/runtime state."""

SYNCABLE_HUB_SETTINGS = frozenset(
    {
        "default_timezone",
        "calendar_refresh_minutes",
        "digest_enabled",
        "digest_time",
        "inbox_retention_days",
        "audit_retention_days",
        "feed_retention_days",
        "feed_max_entries_per_subscription",
        "feed_refresh_minutes",
        "watch_observation_retention_days",
        "watch_max_observations_per_watch",
        "watch_refresh_minutes",
        "message_summary_retention_days",
        "message_max_summaries_per_source",
        "message_refresh_minutes",
        "remove_completed_tasks_after_due_date",
        "canvas_remove_completed_assignments",
        "ui_text_scale",
        "ui_high_contrast",
        "ui_reduced_motion",
        "ui_theme",
        "ui_accent_color",
        "ui_background_color",
        "ui_surface_color",
    }
)
SYNCABLE_DYNAMIC_SETTINGS = frozenset(
    {
        "today_dashboard_layout",
        "today_section_order",
        "today_section_visibility",
        "calendar_view_mode",
        "calendar_selected_ids",
        "news_view_filters",
        "news_selected_subscription_ids",
        "message_category_filter",
    }
)
