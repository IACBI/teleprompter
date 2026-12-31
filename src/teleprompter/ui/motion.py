"""Animation helpers.

Motion here answers something the user did, or shows the script moving; nothing
animates on its own to attract attention. Every duration passes through
:func:`duration`, so one switch turns all of it off for people who find movement
tiring or disorienting.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QObject, QPoint, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from ..theme.tokens import MOTION

_reduced = False


def set_reduced(reduced: bool) -> None:
    """Turn interface animation off (``True``) or back on."""
    global _reduced
    _reduced = reduced


def is_reduced() -> bool:
    return _reduced


def duration(milliseconds: int) -> int:
    """``milliseconds``, or zero while motion is reduced."""
    return 0 if _reduced else milliseconds


class Tween(QVariantAnimation):
    """Animates one float and hands every step to ``apply``.

    Starting a new run picks up from the current value, so interrupting an
    animation half-way never makes it jump.
    """

    def __init__(
        self,
        parent: QObject,
        apply: Callable[[float], None],
        milliseconds: int = MOTION.base,
        easing: QEasingCurve.Type = QEasingCurve.Type.OutCubic,
        value: float = 0.0,
    ) -> None:
        super().__init__(parent)
        self._apply = apply
        self._milliseconds = milliseconds
        self.value = value
        self.setEasingCurve(easing)
        self.valueChanged.connect(self._step)

    def _step(self, value: float) -> None:
        # stop() can still deliver a queued None before the first start.
        if value is not None:
            self.value = float(value)
            self._apply(self.value)

    def jump(self, value: float) -> None:
        """Set the value immediately, cancelling any run in progress."""
        self.stop()
        self.value = value
        self._apply(value)

    def to(self, target: float, *, start: float | None = None) -> None:
        """Animate from ``start`` (or the current value) to ``target``."""
        length = duration(self._milliseconds)
        begin = self.value if start is None else start
        if length == 0 or begin == target:
            self.jump(target)
            return
        self.stop()
        self.setDuration(length)
        self.setStartValue(float(begin))
        self.setEndValue(float(target))
        self.start()


class _Veil(QWidget):
    """A picture of how a widget looked, fading out above its new state."""

    def __init__(self, target: QWidget, picture: QPixmap, milliseconds: int) -> None:
        super().__init__(target)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._picture = picture
        self._fade = Tween(self, lambda _v: self.update(), milliseconds, value=1.0)
        self._fade.finished.connect(self.deleteLater)
        self.setGeometry(target.rect())
        self.show()
        self.raise_()

    def release(self) -> None:
        self._fade.to(0.0)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setOpacity(self._fade.value)
        painter.drawPixmap(0, 0, self._picture)


def crossfade(target: QWidget, change: Callable[[], None], milliseconds: int = MOTION.base) -> None:
    """Run ``change`` and dissolve ``target`` from its old look into the new one.

    The change itself happens at once; only a snapshot is animated, so the
    interface is usable from the first frame.
    """
    if duration(milliseconds) == 0 or not target.isVisible():
        change()
        return
    for stale in target.findChildren(_Veil, options=Qt.FindChildOption.FindDirectChildrenOnly):
        stale.hide()
        stale.deleteLater()
    # Pages are transparent and show the window through them. Taken from the
    # window, the snapshot includes that background and hides what is underneath.
    window = target.window()
    picture = window.grab(QRect(target.mapTo(window, QPoint(0, 0)), target.size()))
    veil = _Veil(target, picture, milliseconds)
    change()
    veil.raise_()
    veil.release()
