from PyQt6 import QtCore

class ResizeTrigger(QtCore.QObject):
  def __init__(self, target, callback):
    super().__init__(target)
    self._callback = callback
    target.installEventFilter(self)

  def eventFilter(self, watched, event):
    if event.type() == QtCore.QEvent.Type.Resize:
      self._callback()
    return super().eventFilter(watched, event)