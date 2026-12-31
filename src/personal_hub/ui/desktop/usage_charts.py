"""Native usage pie/bar charts with complete text legends and privacy clearing."""

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import (
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from personal_hub.screen_time.charts import UsageSlice, usage_slices
from personal_hub.ui.desktop.controls import WheelSafeComboBox
from personal_hub.ui.desktop.motion import Morph

_COLORS = ("#72c9b5", "#83b6ed", "#d9a2e8", "#e9ba78", "#ef929e", "#a8cb79", "#98a6ed", "#a3adb8")


def duration(seconds):
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m {seconds % 60}s"


def label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setMinimumWidth(0)
    return widget


class UsageChartCanvas(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.slices: tuple[UsageSlice, ...] = ()
        self.chart_type = "Pie"
        self.shares = Morph(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_data(self, slices, chart_type):
        changed = (slices, chart_type) != (self.slices, self.chart_type)
        self.slices, self.chart_type = slices, chart_type
        self.setFixedHeight(
            max(190, len(slices) * (self.fontMetrics().lineSpacing() + 14))
            if chart_type == "Bar"
            else 210
        )
        self.setVisible(bool(slices))
        if changed:
            total = sum(item.seconds for item in slices)
            self.shares.move_to({item.label: item.seconds / total for item in slices})
        self.update()

    def paintEvent(self, event):
        if not self.slices:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        total = sum(item.seconds for item in self.slices)
        if self.chart_type == "Pie":
            diameter = min(self.width() - 16, self.height() - 16)
            circle = QRectF((self.width() - diameter) / 2, 8, diameter, diameter)
            angle = 90 * 16
            # The first pie sweeps open; later ones keep a full circle while shares move.
            shown = sum(self.shares.value(item.label) for item in self.slices) or 1
            full = 360 * 16 * (self.shares.progress if self.shares.first else 1)
            remaining = round(full)
            for index, item in enumerate(self.slices):
                span = round(self.shares.value(item.label) / shown * full)
                span = min(remaining, span) if index < len(self.slices) - 1 else remaining
                painter.setBrush(QColor(_COLORS[index]))
                painter.drawPie(circle, angle, span)
                angle += span
                remaining -= span
        else:
            row_height = self.height() / len(self.slices)
            # A bar keeps the length its share has at this moment, against the final scale.
            largest = max(item.seconds for item in self.slices) / total
            metrics = painter.fontMetrics()
            name_width = self.width() * 0.35
            value_width = metrics.horizontalAdvance("100.0%") + 12
            bar_width = max(1, self.width() - name_width - value_width - 12)
            for index, item in enumerate(self.slices):
                y = index * row_height
                painter.setPen(self.palette().color(QPalette.ColorRole.Text))
                painter.drawText(
                    QRectF(0, y, name_width - 8, row_height),
                    Qt.AlignmentFlag.AlignVCenter,
                    metrics.elidedText(
                        item.label, Qt.TextElideMode.ElideRight, int(name_width - 8)
                    ),
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(_COLORS[index]))
                painter.drawRoundedRect(
                    QRectF(
                        name_width,
                        y + row_height * 0.25,
                        max(1, min(bar_width, bar_width * self.shares.value(item.label) / largest)),
                        row_height * 0.5,
                    ),
                    3,
                    3,
                )
                painter.setPen(self.palette().color(QPalette.ColorRole.Text))
                painter.drawText(
                    QRectF(name_width + bar_width + 8, y, value_width, row_height),
                    Qt.AlignmentFlag.AlignVCenter,
                    f"{item.seconds / total:.1%}",
                )

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "slices"):
            self.set_data(self.slices, self.chart_type)


class UsageChartCard(QGroupBox):
    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.heading = title
        self.slices: tuple[UsageSlice, ...] = ()
        self.total_seconds = 0
        layout = QVBoxLayout(self)
        self.total = label()
        layout.addWidget(self.total)
        self.canvas = UsageChartCanvas(self)
        layout.addWidget(self.canvas)
        self.legend = QWidget()
        self.legend_layout = QVBoxLayout(self.legend)
        self.legend_layout.setContentsMargins(0, 0, 0, 0)
        self.legend_rows = []
        for color in _COLORS:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 2, 0, 2)
            swatch = label("●")
            swatch.setStyleSheet(f"color: {color};")
            row_layout.addWidget(swatch)
            text = label()
            text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            row_layout.addWidget(text, 1)
            self.legend_layout.addWidget(row)
            self.legend_rows.append((row, text))
        layout.addWidget(self.legend)
        layout.addStretch()

    def set_data(self, slices, chart_type):
        self.slices = slices
        self.total_seconds = sum(item.seconds for item in slices)
        self.total.setText(
            f"{duration(self.total_seconds)} recorded"
            if slices
            else "No recorded usage in this period."
        )
        descriptions = []
        for index, (row, text) in enumerate(self.legend_rows):
            row.setVisible(index < len(slices))
            if index < len(slices):
                item = slices[index]
                description = f"{item.label} · {duration(item.seconds)} · {item.seconds / self.total_seconds:.1%}"
                descriptions.append(description)
                text.setText(description)
            else:
                text.clear()
        self.legend.setVisible(bool(slices))
        self.canvas.set_data(slices, chart_type)
        self.canvas.setAccessibleName(f"{self.heading} · {chart_type.lower()} chart")
        self.canvas.setAccessibleDescription("\n".join(descriptions))
        self.setAccessibleDescription(self.total.text())

    def clear(self):
        self.set_data((), "Pie")
        self.total.clear()
        self.canvas.setAccessibleDescription("")
        self.setAccessibleDescription("")


class UsageCharts(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.apps = {}
        self.sites = {}
        self.app_rules = {}
        self.site_rules = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.caption = label()
        layout.addWidget(self.caption)
        choices = QFormLayout()
        choices.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.chart_type = WheelSafeComboBox()
        self.chart_type.addItems(["Pie", "Bar"])
        self.chart_type.setAccessibleName("Usage chart type")
        self.group_by = WheelSafeComboBox()
        self.group_by.addItems(["Apps and websites", "Categories"])
        self.group_by.setAccessibleName("Usage chart grouping")
        choices.addRow(label("Chart type"), self.chart_type)
        choices.addRow(label("Group by"), self.group_by)
        layout.addLayout(choices)
        self.cards = QGridLayout()
        self.app_chart = UsageChartCard("App screen time")
        self.site_chart = UsageChartCard("Website time")
        self.cards.addWidget(self.app_chart, 0, 0)
        self.cards.addWidget(self.site_chart, 0, 1)
        layout.addLayout(self.cards)
        self.help = label(
            "Each chart covers its own recorded total. App and website time may overlap; "
            "do not add them together. Up to eight segments; Other includes the remaining items."
        )
        layout.addWidget(self.help)
        self.chart_type.currentIndexChanged.connect(self.refresh)
        self.group_by.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def set_usage(self, apps, sites, app_rules, site_rules, *, caption):
        self.apps, self.sites = dict(apps), dict(sites)
        self.app_rules, self.site_rules = dict(app_rules), dict(site_rules)
        self.caption.setText(caption)
        self.setAccessibleName(caption)
        self.refresh()
        self.show()

    def refresh(self, *_):
        by_category = self.group_by.currentText() == "Categories"
        for card, totals, rules, website in (
            (self.app_chart, self.apps, self.app_rules, False),
            (self.site_chart, self.sites, self.site_rules, True),
        ):
            card.set_data(
                usage_slices(totals, rules, website=website, by_category=by_category),
                self.chart_type.currentText(),
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = self.width() < self.fontMetrics().horizontalAdvance("M") * 70
        self.cards.addWidget(self.site_chart, 1 if stacked else 0, 0 if stacked else 1)

    def clear(self):
        self.apps, self.sites, self.app_rules, self.site_rules = {}, {}, {}, {}
        self.caption.clear()
        self.setAccessibleName("")
        self.app_chart.clear()
        self.site_chart.clear()
        self.hide()
