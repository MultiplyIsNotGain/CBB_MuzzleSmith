"""CBB MuzzleSmith - mouse clicks in Nuke's 2D viewer: click the object to drop a pin, drag it to pose.

Nuke has no official way to hear about viewer clicks, so we listen on the viewer's own window. To learn where a click
is in the picture we send the viewer a Ctrl+click of our own and read the colour sampler's box, then put that back."""
import nuke

try: from PySide6 import QtCore, QtGui, QtWidgets
except ImportError: QtCore = None

_ears = {}
EMPTY = (-.5, -.3, .5, .3)       # the sampler's box when nobody is using it


def sample(win, v, x, y, button=None):
    """Ctrl+click this spot of the viewer, and give what the colour sampler's box then says."""
    P = QtCore.QPointF(x, y); G = QtCore.QPointF(win.mapToGlobal(P.toPoint())); Q = QtCore.Qt; E = QtCore.QEvent; button = button or Q.LeftButton
    for t, held in ((E.MouseButtonPress, button), (E.MouseButtonRelease, Q.NoButton)):
        QtWidgets.QApplication.sendEvent(win, QtGui.QMouseEvent(t, P, G, button, held, Q.ControlModifier))
    return tuple(v["colour_sample_bbox"].value())[:2]


class Ear(QtCore.QObject if QtCore else object):
    def __init__(self, win, box):
        super().__init__(win); self.win, self.box, self.pin, self.deaf, self.held = win, box, None, False, (None, None); win.installEventFilter(self)

    def learn(self, n):
        """Work out how the viewer is zoomed and panned: two samples far apart are enough."""
        v = nuke.toNode(self.box.windowTitle()) or nuke.activeViewer().node(); k = v["colour_sample_bbox"]; old = k.value()
        w, h = self.win.width(), self.win.height(); a, b = (w * .1, h * .1), (w * .9, h * .9); self.deaf = True; nuke.Undo.disable()
        try: p, q = sample(self.win, v, *a), sample(self.win, v, *b)
        finally:
            if max(abs(i - j) for i, j in zip(old, EMPTY)) < 1e-3: sample(self.win, v, *a, button=QtCore.Qt.RightButton)        # nothing was sampled: Ctrl+right click clears it
            k.setValue(old); nuke.Undo.enable(); self.deaf = False
        W, H = n.width(), n.height(); half = W / 2.
        if abs(q[0] - p[0]) < 1e-6 or abs(q[1] - p[1]) < 1e-6: return False
        self.sx, self.sy = (q[0] - p[0]) * half / (b[0] - a[0]), (q[1] - p[1]) * half / (b[1] - a[1])
        self.ox, self.oy = p[0] * half + W / 2. + .5 - a[0] * self.sx, p[1] * half + H / 2. + .5 - a[1] * self.sy
        return True

    def nodes(self):
        """The node being dragged on, and its grade mode group. Looked up once a drag: Nuke Indie allows about ten lookups until it is next idle, and a fast drag never lets it be."""
        import cbb_object_grade as grade
        if self.held[0] is None:
            n = nuke.toNode(self.node); g = grade.stand(n) if self.pin in ("light", "colour", "push", "swing") else None
            if n is None: raise RuntimeError("Nuke is too busy to drag just now. Try again.")
            self.held = n, g; grade.hold(n, g)
        return self.held

    def let_go(self):
        import cbb_object_grade as grade
        if self.pin is None: self.held = None, None; grade.hold(None, None)

    def at(self, e): p = e.position(); return self.ox + p.x() * self.sx, self.oy + p.y() * self.sy

    def eventFilter(self, _, e):
        t = e.type(); E = QtCore.QEvent
        if self.deaf or t not in (E.MouseButtonPress, E.MouseButtonDblClick, E.MouseMove, E.MouseButtonRelease): return False
        import cbb_object as c, cbb_object_grade as grade
        try:
            if t == E.MouseMove:
                if self.pin is None: return False
                (n, g), xy = self.nodes(), self.at(e)
                if self.pin == "light":
                    if self.moved or max(abs(xy[0] - self.start[0]) / abs(self.sx), abs(xy[1] - self.start[1]) / abs(self.sy)) > 2: self.moved = True; grade.drag(n, g, [a + b for a, b in zip(xy, self.off)])
                    return True
                if self.pin == "colour": grade.pick(n, g, xy, k=self.knob); return True
                if self.pin == "push": H = float(g.height()); grade.push(n, g, (xy[0] - self.start[0]) / H, (xy[1] - self.start[1]) / H); self.start = xy; return True
                if self.pin == "swing": H = float(g.height()); grade.swing(n, g, (xy[0] - self.start[0]) / H, (self.start[1] - xy[1]) / H); self.start = xy; return True
                if self.moved or max(abs(xy[0] - self.start[0]) / abs(self.sx), abs(xy[1] - self.start[1]) / abs(self.sy)) > 2:
                    self.moved = True; c.pin_to(n, self.pin, [a + b for a, b in zip(xy, self.off)])
                return True
            if t == E.MouseButtonRelease:
                if self.pin is None: return False
                (n, g), i = self.nodes(), self.pin; self.pin = None; later(self.let_go)
                if i == "light": grade.drop(n); return True
                if i in ("swing", "push"): return True
                if i == "colour":
                    grade.pick(n, g, self.at(e), True, self.knob); b = eyedropper() if self.knob else None
                    if b is not None: later(b.click)          # it has done its job, so turn it off, and the case comes back
                    return True
                c.pin_done(n, i, self.moved); return True
            shift = e.modifiers() == QtCore.Qt.ShiftModifier; lit = grade.listening(nuke.toNode(self.box.windowTitle())) if e.button() == QtCore.Qt.LeftButton else None; b = eyedropper() if lit else None
            if b is not None:                            # Nuke's eyedropper picks nothing here, so the tool does it, with or without Ctrl
                self.knob = dropper_for(b, lit[0])
                if not self.knob: return False
                k = lit[0][self.knob]; was = k.toScript(); ok = self.learn(lit[1])
                if k.toScript() != was:
                    with c._Quiet(lit[0]), c._NoUndo(): k.fromScript(was)
                if not ok: return False
                self.pin, self.node, self.group = "colour", lit[0].fullName(), lit[1].fullName(); grade.pick(lit[0], lit[1], self.at(e), k=self.knob); return True
            if e.button() == QtCore.Qt.MiddleButton and e.modifiers() == QtCore.Qt.NoModifier:          # inside the ring it moves the case. Anywhere else it is Nuke's own pan
                lit = grade.listening(nuke.toNode(self.box.windowTitle()))
                if not lit or lit[1]["plain"].value() or not self.learn(lit[1]) or not grade.inside(lit[1], self.at(e)): return False
                self.pin, self.node, self.group, self.start = "push", lit[0].fullName(), lit[1].fullName(), self.at(e); return True
            if e.button() != QtCore.Qt.LeftButton or not (shift or e.modifiers() == QtCore.Qt.NoModifier): return False
            v = nuke.toNode(self.box.windowTitle()); lit = grade.listening(v)
            if lit:
                if not self.learn(lit[1]): return False
                if lit[1]["picking"].value(): self.knob = None; self.pin, self.node, self.group = "colour", lit[0].fullName(), lit[1].fullName(); grade.pick(lit[0], lit[1], self.at(e)); return True
                if lit[1]["plain"].value(): return True
                if shift: self.pin, self.node, self.group, self.start = "swing", lit[0].fullName(), lit[1].fullName(), self.at(e); return True
                self.off = grade.grab(lit[0], lit[1], self.at(e), 16 * abs(self.sx))
                if self.off is None: return False        # empty picture: nothing to move
                self.pin, self.node, self.group, self.start, self.moved = "light", lit[0].fullName(), lit[1].fullName(), self.at(e), False; return True
            n = c.listening(v)
            if not n or not self.learn(n): return False
            xy = self.at(e); hit = c.press(n, xy, 10 * abs(self.sx), shift)
            if hit is None: return False
            if shift: return True
            self.pin, spot = hit; self.off = [a - b for a, b in zip(spot, xy)]; self.start, self.moved, self.node = xy, False, n.fullName(); return True
        except Exception as error:
            self.pin = None; self.let_go(); nuke.tprint("CBB MuzzleSmith: %s" % error); return False


def dragging(): return any(e.pin is not None for e in _ears.values())


def listen():
    """Listen on every 2D viewer that is open now. Quick, so it is called often."""
    if not QtCore or not nuke.GUI: return
    wins = [w for w in QtGui.QGuiApplication.allWindows() if "GLWindow" in w.metaObject().className()]
    if all(id(w) in _ears for w in wins): return
    for box in QtWidgets.QApplication.allWidgets():
        if box.metaObject().className() != "Viewer_Window": continue
        for c in box.findChildren(QtWidgets.QWidget):
            if c.metaObject().className() != "QWindowContainer": continue
            for w in wins:
                if id(w) not in _ears and w.mapToGlobal(QtCore.QPoint(0, 0)) == c.mapToGlobal(QtCore.QPoint(0, 0)) and w.width() == c.width():
                    _ears[id(w)] = Ear(w, box); w.destroyed.connect(lambda *_, k=id(w): _ears.pop(k, None))


_bars, _drops = set(), {}


def eyedropper():
    """The one of Nuke's own eyedroppers that is on, or None."""
    return next((b for b in QtWidgets.QApplication.allWidgets() if b.metaObject().className() == "Eyedropper_Button" and b.isVisible() and b.isChecked()), None)


def dropper_for(b, n):
    """Which of this node's colours the eyedropper belongs to, or None. The row it sits in has the control's name in its tip, and the panel's header has the node's."""
    knob, w = None, b
    while w is not None:
        if knob is None: knob = next((k for k in ("sh_lightcol", "rm_col", "sh_tone") if "<b>%s</b>" % k in w.toolTip()), None)
        names = [e.text() for e in w.findChildren(QtWidgets.QLineEdit)] if knob else []
        if n.name() in names or n.fullName() in names: return knob
        if any(nuke.exists(t) for t in names if t): return None
        w = w.parentWidget()
    return None


def drops():
    """Hear about it when an eyedropper on a panel is turned on or off."""
    def turned(*_):
        import cbb_object_grade as grade
        try: grade.peek(eyedropper() is not None)
        except Exception as error: nuke.tprint("CBB MuzzleSmith: %s" % error)
    for b in QtWidgets.QApplication.allWidgets():
        if b.metaObject().className() != "Eyedropper_Button" or id(b) in _drops or not hasattr(b, "toggled"): continue
        _drops[id(b)] = b; b.destroyed.connect(lambda *_, k=id(b): _drops.pop(k, None)); b.toggled.connect(turned)


def tabs():
    """Hear about it when you go to the Muzzle flashes tab. Nuke doesn't tell a node which of its tabs is showing."""
    if not QtCore or not nuke.GUI: return
    drops()
    for bar in QtWidgets.QApplication.allWidgets():
        if not isinstance(bar, QtWidgets.QTabBar) or id(bar) in _bars: continue
        names = [bar.tabText(i) for i in range(bar.count())]
        if "Muzzle flashes" not in names or "Object" not in names: continue
        _bars.add(id(bar)); bar.destroyed.connect(lambda *_, k=id(bar): _bars.discard(k)); bar.currentChanged.connect(lambda i, b=bar: _turned(b, i)); _turned(bar, bar.currentIndex())


def turn_to(first, name):
    """Bring this tab forward on every open panel whose first tab is called first."""
    for bar in QtWidgets.QApplication.allWidgets():
        if isinstance(bar, QtWidgets.QTabBar) and bar.count() and bar.tabText(0) == first:
            for i in range(bar.count()):
                if bar.tabText(i) == name: bar.setCurrentIndex(i)


def _turned(bar, i):
    import cbb_object_camera as camera, cbb_object_flash as flash
    try:
        name = bar.tabText(i); w = bar
        if name not in ("Object", "Camera", "Muzzle flashes", "Muzzle smoke", "Shells", "Output"): return
        while w is not None:                                        # the panel's own header has the node's name in it
            for e in w.findChildren(QtWidgets.QLineEdit):
                n = nuke.toNode(e.text()) if e.text() else None
                if n is not None and n.knob("stage") and n.knob("fl_status"):
                    if name == "Camera": camera.note(n)
                    return flash.stage(n, name not in ("Object", "Camera"))
            w = w.parentWidget()
    except Exception as error: nuke.tprint("CBB MuzzleSmith: %s" % error)


def later(what, ms=0): QtCore.QTimer.singleShot(ms, what)


class Wait(QtCore.QObject):
    """Holds back clicks and keys, with a waiting pointer, while a short job runs. An undo in the middle of a render can take Nuke down."""
    HELD = (QtCore.QEvent.KeyPress, QtCore.QEvent.Shortcut, QtCore.QEvent.ShortcutOverride, QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonDblClick, QtCore.QEvent.Wheel)

    def eventFilter(self, w, e): return e.type() in self.HELD

    def __enter__(self): self.app = QtWidgets.QApplication.instance(); self.app.installEventFilter(self); self.app.setOverrideCursor(QtCore.Qt.WaitCursor)

    def __exit__(self, *a): self.app.removeEventFilter(self); self.app.restoreOverrideCursor()
