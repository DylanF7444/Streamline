"""Shared native presentation rules; application palettes remain user controlled."""

from __future__ import annotations


def workspace_stylesheet(
    *,
    surface: str,
    background: str,
    text: str,
    muted: str,
    border: str,
    accent: str,
    selected: str,
) -> str:
    return f"""
/* Unified workspace shell and feature surfaces. */
#personalHubNavigation {{ background: {surface}; }}
#workspaceChrome {{ background: {background}; border-bottom: 1px solid {border}; }}
#workspaceModeSwitch {{ background: {background}; border-radius: 8px; }}
QPushButton[hubMode="true"], QPushButton[hubSection="true"] {{
    background: transparent; border: 1px solid transparent; color: {muted};
    padding: 5px 8px; border-radius: 6px;
}}
QPushButton[hubMode="true"]:checked, QPushButton[hubSection="true"]:checked {{
    background: {selected}; color: {text}; border-color: {border}; font-weight: 600;
}}
QPushButton[hubNavigation="true"]:checked {{
    background: {selected}; border: 1px solid {border}; color: {text};
}}
#persistentClockDisplay {{ background: {background}; border: 0; }}
#persistentClockWeekday {{ color: {muted}; font-size: 9pt; }}
#persistentClockDate {{ font-size: 10pt; }}
#persistentClockTime {{ font-size: 12pt; font-weight: 600; }}
#persistentClockTimezone {{ color: {muted}; font-size: 9pt; }}
#pageTitle {{ font-size: 20pt; font-weight: 600; }}
#pageHeader {{ padding-bottom: 4px; }}
#workspaceSectionBar {{ border-bottom: 1px solid {border}; padding-bottom: 6px; }}
#workspaceSections, #workspaceSectionBar {{ background: transparent; }}
QGroupBox, QFrame[hubSurface="true"], #webWatchPanel {{
    background: {surface}; color: {text}; border: 1px solid {border};
    border-radius: 9px; margin-top: 12px; padding: 16px 12px 12px;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 5px; color: {text}; }}
#todayCard, #taskEditorPanel, #calendarEventDetailsPanel, #diagnosticsView,
#newsSubscriptionEditor, #newsSubscriptionsPanel, #newsFiltersPanel {{
    background: {surface}; border: 1px solid {border}; border-radius: 9px;
}}
#homeSummaryCard {{ background: transparent; border: 0; border-radius: 0; }}
#homeSummary {{ border-bottom: 1px solid {border}; padding-bottom: 8px; }}
#homeSummaryValue {{ color: {text}; font-size: 24pt; font-weight: 600; }}
#homeSummaryLabel {{ color: {muted}; }}
#focusClock {{ font-size: 28pt; font-weight: 600; color: {text}; }}
#taskFocusPanel {{ background: {surface}; border: 1px solid {border}; border-radius: 9px; }}
#dashboardGridPanel {{ background: transparent; border: 0; }}
#dashboardWidgetCard {{ background: {surface}; border-radius: 9px; }}
#newsReader, #sourceInspector, #activityInspector, #reflectionEditor {{
    background: {surface}; border: 1px solid {border}; border-radius: 9px;
}}
QSplitter::handle {{ background: {background}; width: 10px; height: 10px; }}
QTabWidget::pane {{ border: 0; background: transparent; }}
QTabBar::tab {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: {muted}; padding: 7px 12px; margin-right: 3px;
}}
QTabBar::tab:selected {{ background: {selected}; border-color: {border}; color: {text}; }}
#motionIndicator {{ background: {accent}; border-radius: 1px; }}
QTableView {{ gridline-color: {border}; background: {surface}; }}
QHeaderView::section {{
    background: {background}; color: {muted}; border: 0;
    border-bottom: 1px solid {border}; padding: 9px 8px; font-weight: 500;
}}
QTableView::item {{ padding: 6px 8px; border-bottom: 1px solid {border}; }}
QProgressBar {{ border: 0; background: {background}; }}
QPushButton:focus, QPushButton[hubMode="true"]:focus,
QPushButton[hubSection="true"]:focus {{ border: 2px solid {accent}; }}
"""
