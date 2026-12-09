"""Where and how big the window opens (shell/placement.py): as it was when
last closed, its size and place, maximised or not; the first time, or when
that no longer fits (saved on a desktop monitor, opened on a laptop), fitted
to the screen: the default size, centred, when it fits, else maximised."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import time
from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication
app = QApplication([])
from PyQt6.QtGui import QGuiApplication
from ampm_viewer.shell import placement
from ampm_viewer.shell.settings import app_settings
from ampm_viewer.shell.window import MIN_WINDOW_SIZE, MainWindow

def pump(n=20):
    for _ in range(n): app.processEvents(); time.sleep(0.002)

# How it opens on a screen, by its free area.
D = placement.DEFAULT_SIZE
assert placement.opening(QRect(0, 0, 1920, 1032), MIN_WINDOW_SIZE) == (D, False), "desktop"
laptop = QRect(0, 0, 1280, 672)               # 1920 x 1080 at 150 %, less the taskbar
assert placement.opening(laptop, MIN_WINDOW_SIZE) == (QSize(1216, 638), True)
assert placement.opening(QRect(0, 0, 640, 480), MIN_WINDOW_SIZE) == (MIN_WINDOW_SIZE, True)

class Screen:                                 # the laptop, right of another screen
    def availableGeometry(self): return QRect(1920, 0, 1280, 672)

w = MainWindow()
assert placement.fit_to_screen(w, Screen()), "maximised on the laptop"
assert w.size() == QSize(1216, 638) and QRect(1920, 0, 1280, 672).contains(w.geometry())
w.close(); w.deleteLater(); pump()
print("fitted to the screen: the default size when it fits, else maximised")

# Nothing saved: fitted (the test screen is smaller than the default).
app_settings().remove("window"); app_settings().sync()
free = QGuiApplication.primaryScreen().availableGeometry()
w = MainWindow(); placement.show_placed(w); pump()
assert free.width() < D.width() or free.height() < D.height()
assert w.isMaximized(), (w.windowState(), w.geometry())
assert w.normalGeometry().width() <= free.width() or w.normalGeometry().width() == MIN_WINDOW_SIZE.width()
w.close(); w.deleteLater(); pump()

# Closed at a size and place: opens there.
w = MainWindow(); w.show(); pump()
w.setGeometry(QRect(0, 40, 800, 560)); pump()          # (the test screen: 800 wide)
where = w.geometry()
w.close(); w.deleteLater(); pump()
assert app_settings().value(placement.SIZE_KEY) == where.size()
w = MainWindow(); placement.show_placed(w); pump()
assert not w.isMaximized() and w.geometry() == where, (w.geometry(), where)
print(f"opens as it was closed: {where.width()}x{where.height()} at {where.x()},{where.y()}")

# Closed maximised: opens maximised, its restored size kept.
w.showMaximized(); pump()
w.close(); w.deleteLater(); pump()
w = MainWindow(); placement.show_placed(w); pump()
assert w.isMaximized(), w.windowState()
n = w.normalGeometry()   # (within the border Qt allows for a restored frameless window)
assert abs(n.width() - where.width()) <= 4 and abs(n.height() - where.height()) <= 4, (n, where)
w.close(); w.deleteLater(); pump()
print("closed maximised: opens maximised")

# Saved bigger than this screen (a desktop monitor's): fitted instead.
w = MainWindow(); w.show(); pump()
w.setGeometry(QRect(0, 0, 2400, 1300)); pump()
w.close(); w.deleteLater(); pump()
assert app_settings().value(placement.SIZE_KEY) == QSize(2400, 1300)
w = MainWindow(); placement.show_placed(w); pump()
assert w.isMaximized(), "too big for this screen: fitted (maximised here)"
assert w.normalGeometry().width() < 2400
w.close(); w.deleteLater(); pump()
print("a size too big for the screen it opens on is fitted to it")
print("ALL OK")
