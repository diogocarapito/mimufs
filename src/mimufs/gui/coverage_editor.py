"""01 Projeto › Definições avançadas: how far each adjustable report's months may sit from the
project period (``CoverageRule``; P06.01.01.L03 today; Diogo, 2026-12-29).

One block per report: months before the start that are accepted, the period's last months that
are not required, and months after the end accepted with a warning. "Repor predefinições" puts
back the report's defaults (from its YAML). Saving goes through "Guardar" on the page.
A year report (P05.R01), or a coverage report whose spec sets ``min_months`` (P05.01.L02), also
shows how many months suffice (0: every month; Diogo, 2027-01-02).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QSpinBox, QVBoxLayout, QWidget

from mimufs.core.specs.models import CoverageRule, MimufReportSpec, MonthCoverageSlots, YearSlots
from mimufs.gui import strings_pt as S
from mimufs.gui.widgets import clear, label

#: field -> (label, help, maximum)
FIELDS: tuple[tuple[str, str, str, int], ...] = (
    ("before", S.COVERAGE_BEFORE, S.COVERAGE_BEFORE_HELP, 12),
    ("optional_last", S.COVERAGE_OPTIONAL, S.COVERAGE_OPTIONAL_HELP, 11),
    ("after", S.COVERAGE_AFTER, S.COVERAGE_AFTER_HELP, 11),
)
MIN_MONTHS = ("min_months", S.COVERAGE_MIN, S.COVERAGE_MIN_HELP, 12)


def fields_of(spec: MimufReportSpec) -> tuple[tuple[str, str, str, int], ...]:
    """The settings a report offers: a year report only ``min_months``; a coverage report the
    three tolerances, plus ``min_months`` when its spec sets one."""
    slots = spec.slots
    if isinstance(slots, YearSlots):
        return (MIN_MONTHS,)
    if isinstance(slots, MonthCoverageSlots):
        return FIELDS + ((MIN_MONTHS,) if slots.coverage.min_months else ())
    return ()


class CoverageEditor(QWidget):
    """The tolerances of every adjustable report, folded behind "Definições avançadas ▸"."""

    changed = Signal()  # opened, closed or reset: the page's height changes

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.opened = False  # isVisible() is False while the page itself is hidden
        self.body = QWidget()
        self.toggle = QPushButton(S.ADVANCED_SHOW)
        self.toggle.setProperty("variant", "link")
        self.toggle.clicked.connect(lambda: self.set_open(not self.opened))
        row = QHBoxLayout()
        row.addWidget(self.toggle)
        row.addStretch(1)
        lay.addLayout(row)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(6)
        self.body.setVisible(False)
        lay.addWidget(self.body)
        self.boxes: dict[str, dict[str, QSpinBox]] = {}
        self.defaults: dict[str, CoverageRule] = {}
        self.reset_buttons: dict[str, QPushButton] = {}

    def set_open(self, opened: bool) -> None:
        self.opened = opened
        self.body.setVisible(opened)
        self.toggle.setText(S.ADVANCED_HIDE if opened else S.ADVANCED_SHOW)
        self.changed.emit()

    def set_rules(self, reports: Sequence[MimufReportSpec], rules: Mapping[str, CoverageRule],
                  *, opened: bool = False) -> None:  # fmt: skip
        """``reports``: the adjustable ones; ``rules``: the project's tolerance of each."""
        clear(self.body_layout)
        self.boxes, self.defaults, self.reset_buttons = {}, {}, {}
        self.setVisible(bool(reports))
        self.body_layout.addWidget(label(S.ADVANCED_BODY, "muted", wrap=True))
        for spec in reports:
            fields = fields_of(spec)
            if not fields or not isinstance(spec.slots, MonthCoverageSlots | YearSlots):
                continue
            self.defaults[spec.code] = spec.slots.coverage
            self.body_layout.addWidget(
                label(S.COVERAGE_REPORT.format(title=spec.nav_title, code=spec.code), "h3")
            )
            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(2)
            boxes: dict[str, QSpinBox] = {}
            rule = rules.get(spec.code, spec.slots.coverage)
            for n, (field, title, help_text, maximum) in enumerate(fields):
                box = QSpinBox()
                box.setRange(0, maximum)
                box.setSuffix(S.COVERAGE_MONTHS)
                if field == "min_months":
                    box.setSpecialValueText(S.COVERAGE_MIN_ALL)  # 0: every month
                box.setValue(int(getattr(rule, field)))
                box.setAccessibleName(title)
                boxes[field] = box
                grid.addWidget(label(title, "body"), 2 * n, 0)
                grid.addWidget(box, 2 * n, 1)
                grid.addWidget(label(help_text, "small", wrap=True), 2 * n + 1, 0, 1, 2)
            grid.setColumnStretch(0, 1)
            self.body_layout.addLayout(grid)
            reset = QPushButton(S.COVERAGE_RESET)
            reset.setProperty("variant", "link")
            reset.clicked.connect(lambda _=False, code=spec.code: self.reset(code))
            self.reset_buttons[spec.code] = reset
            line = QHBoxLayout()
            line.addWidget(reset)
            line.addStretch(1)
            self.body_layout.addLayout(line)
            self.boxes[spec.code] = boxes
        self.opened = opened
        self.body.setVisible(opened)
        self.toggle.setText(S.ADVANCED_HIDE if opened else S.ADVANCED_SHOW)

    def reset(self, code: str) -> None:
        """The report's defaults (saved with "Guardar")."""
        default = self.defaults[code]
        for field, box in self.boxes[code].items():
            box.setValue(int(getattr(default, field)))

    def rules(self) -> dict[str, CoverageRule]:
        """What "Guardar" sends to ``Project.update_info(coverage=)``."""
        return {  # fields not shown keep the report's default
            code: self.defaults[code].model_copy(
                update={field: box.value() for field, box in boxes.items()}
            )
            for code, boxes in self.boxes.items()
        }
