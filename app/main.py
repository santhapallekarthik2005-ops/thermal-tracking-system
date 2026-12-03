#!/usr/bin/env python3
"""
THERMAL TRACKING SYSTEM — Raspberry Pi Dashboard

Reads serial lines from the Black Pill over /dev/serial0 at 115200 baud
and displays live status: MCU health, sensor readings, servo position,
communication state, and a scrolling event log.

Two line formats are parsed:

    BLACKPILL=ONLINE,BLUEPILL=ONLINE,HB=42
    THERMAL,S1=1200,S2=1300,S3=1400,DIR=LEFT,SERVO=1500,SPI=OK

Any field whose input stops arriving for STALE_TIMEOUT seconds is
automatically greyed out. This makes wiring faults visually obvious.
"""

import os
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFont, QPainter, QColor, QPen, QBrush
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QTextEdit, QFrame, QPushButton, QSizePolicy,
)

try:
    import serial
except ImportError:
    print("ERROR: pyserial not installed. Run: pip install pyserial")
    sys.exit(1)


# ---------------------------------------------------------------------
#  Configuration
# ---------------------------------------------------------------------
SERIAL_PORT    = "/dev/serial0"
BAUD_RATE      = 115200
STALE_TIMEOUT  = 3.0        # seconds without data before greying out
# Create a folder for today's date, and a file for the exact time
_now = datetime.now()
LOG_DIR  = Path.home() / "thermal_tracking_system" / "logs" / _now.strftime("%Y-%m-%d")
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / _now.strftime("run_%H-%M-%S.log")


# ---------------------------------------------------------------------
#  Status circle widget
#
#  A round indicator with an outline colour that reflects state.
#  Text (name + status) is drawn below the circle.
# ---------------------------------------------------------------------
class StatusCircle(QWidget):
    STATE_OK      = "ok"        # blue outline
    STATE_FAULT   = "fault"     # red outline
    STATE_WARN    = "warn"      # orange outline
    STATE_UNKNOWN = "unknown"   # grey outline

    COLORS = {
        STATE_OK:      "#00A8FF",
        STATE_FAULT:   "#FF3232",
        STATE_WARN:    "#FFB000",
        STATE_UNKNOWN: "#666666",
    }

    def __init__(self, name, detail="", circle_size=40, parent=None):
        super().__init__(parent)
        self.name = name
        self.detail = detail
        self.state = self.STATE_UNKNOWN
        self.circle_size = circle_size
        self.setMinimumSize(140, 120)

    def set_state(self, state, detail=None):
        self.state = state
        if detail is not None:
            self.detail = detail
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        # Centre the circle horizontally near the top
        circle_r = self.circle_size // 2
        cx = w // 2
        cy = circle_r + 8

        # Draw the circle: white fill, coloured outline
        outline_colour = QColor(self.COLORS.get(self.state, "#666666"))
        painter.setPen(QPen(outline_colour, 3))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawEllipse(cx - circle_r, cy - circle_r,
                            self.circle_size, self.circle_size)

        # Component name (white)
        painter.setPen(QPen(QColor("#FFFFFF")))
        name_font = QFont("Sans", 10, QFont.Bold)
        painter.setFont(name_font)
        text_y = cy + circle_r + 24
        painter.drawText(0, text_y, w, 20, Qt.AlignHCenter, self.name)

        # Status / value text (colour matches outline)
        painter.setPen(QPen(outline_colour))
        detail_font = QFont("Sans", 9)
        painter.setFont(detail_font)
        painter.drawText(0, text_y + 20, w, 18, Qt.AlignHCenter, self.detail)


# ---------------------------------------------------------------------
#  Serial reader thread
#
#  Runs in the background so the UI never freezes on a blocking read.
#  Emits one signal per complete line. The UI thread only touches
#  Qt objects, never the serial port.
# ---------------------------------------------------------------------
class SerialReader(QThread):
    line_received      = Signal(str)
    connection_changed = Signal(bool, str)

    def __init__(self, port, baud):
        super().__init__()
        self.port = port
        self.baud = baud
        self._running = True

    def run(self):
        try:
            ser = serial.Serial(self.port, self.baud, timeout=1.0)
            self.connection_changed.emit(True, f"Connected: {self.port}")
        except Exception as exc:
            self.connection_changed.emit(False, f"Open failed: {exc}")
            return

        try:
            while self._running:
                try:
                    raw = ser.readline()
                    if not raw:
                        continue
                    line = raw.decode("utf-8", errors="replace").strip()
                    if line:
                        self.line_received.emit(line)
                except serial.SerialException as exc:
                    self.connection_changed.emit(False, f"Read error: {exc}")
                    break
        finally:
            try:
                ser.close()
            except Exception:
                pass
            self.connection_changed.emit(False, "Disconnected")

    def stop(self):
        self._running = False


# ---------------------------------------------------------------------
#  Line parsers
#
#  Both functions are defensive: malformed input returns None, the
#  caller ignores it. This is important because a cracked UART wire
#  can generate partial lines, and the UI must not crash.
# ---------------------------------------------------------------------
def parse_status(line):
    """'BLACKPILL=ONLINE,BLUEPILL=ONLINE,HB=42' -> dict or None"""
    if not line.startswith("BLACKPILL="):
        return None

    fields = {}
    for part in line.split(","):
        if "=" not in part:
            return None
        key, _, value = part.partition("=")
        fields[key.strip()] = value.strip()

    if "BLACKPILL" not in fields or "BLUEPILL" not in fields:
        return None
    return fields


def parse_thermal(line):
    """'THERMAL,S1=...,S2=...,...' -> dict or None"""
    if not line.startswith("THERMAL,"):
        return None

    fields = {}
    parts = line.split(",")
    for part in parts[1:]:
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        fields[key.strip()] = value.strip()

    if not all(k in fields for k in ("S1", "S2", "S3")):
        return None
    return fields


def direction_label(code):
    return {
        "NONE": "NONE", "TOP": "TOP", "RIGHT": "RIGHT",
        "LEFT": "LEFT", "UNKNOWN": "UNKNOWN",
    }.get(code, code)


# ---------------------------------------------------------------------
#  Main dashboard
# ---------------------------------------------------------------------
class Dashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Thermal Tracking System")
        self.resize(1000, 600)
        self.setStyleSheet("background-color: #000000;")

        self.last_status_time  = 0.0
        self.last_thermal_time = 0.0
        self.reader = None

        self._build_ui()

        # Stale-data check every 500 ms
        self.stale_timer = QTimer(self)
        self.stale_timer.timeout.connect(self._check_stale)
        self.stale_timer.start(500)

        # Auto-connect
        QTimer.singleShot(300, self._connect)

    # ---------- UI construction ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(20)

        # Left side: the status area
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setSpacing(10)

        # Title
        title = QLabel("THERMAL TRACKING SYSTEM")
        title.setStyleSheet(
            "color: #FFFFFF; font-size: 20pt; font-weight: bold; "
            "letter-spacing: 3px;"
        )
        title.setAlignment(Qt.AlignHCenter)
        left_layout.addWidget(title)

        # Connection bar
        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        self.conn_label = QLabel(f"{SERIAL_PORT} @ {BAUD_RATE}   •   Connecting…")
        self.conn_label.setStyleSheet("color: #888888; font-size: 10pt;")
        bar_layout.addWidget(self.conn_label)
        bar_layout.addStretch()
        self.pause_btn = QPushButton("Pause UI")
        self.pause_btn.setStyleSheet(
            "background: #202020; color: #FFFFFF; padding: 6px 14px; "
            "border: 1px solid #444; border-radius: 4px;"
        )
        self.pause_btn.clicked.connect(self._toggle_pause)
        bar_layout.addWidget(self.pause_btn)

        self.pause_btn = QPushButton("Pause UI")
        self.pause_btn.setStyleSheet(
            "background: #202020; color: #FFFFFF; padding: 6px 14px; "
            "border: 1px solid #444; border-radius: 4px;"
        )
        self.pause_btn.clicked.connect(self._toggle_pause)
        bar_layout.addWidget(self.pause_btn)

        self.reconnect_btn = QPushButton("Reconnect")
        self.reconnect_btn.setStyleSheet(
            "background: #202020; color: #FFFFFF; padding: 6px 14px; "
            "border: 1px solid #444; border-radius: 4px;"
        )
        self.reconnect_btn.clicked.connect(self._connect)
        bar_layout.addWidget(self.reconnect_btn)
        left_layout.addWidget(bar)

        left_layout.addWidget(self._divider())

        # Row 1: the two MCUs
        mcu_row = QWidget()
        mcu_layout = QHBoxLayout(mcu_row)
        mcu_layout.setSpacing(40)
        mcu_layout.addStretch()
        self.blue_pill  = StatusCircle("BLUE PILL",  "OFFLINE", circle_size=56)
        self.black_pill = StatusCircle("BLACK PILL", "OFFLINE", circle_size=56)
        mcu_layout.addWidget(self.blue_pill)
        mcu_layout.addWidget(self.black_pill)
        mcu_layout.addStretch()
        left_layout.addWidget(mcu_row)

        left_layout.addWidget(self._divider())

        # Row 2: the three sensors
        sensor_row = QWidget()
        sensor_layout = QHBoxLayout(sensor_row)
        sensor_layout.setSpacing(40)
        sensor_layout.addStretch()
        self.sensors = []
        for i in range(1, 4):
            c = StatusCircle(f"SENSOR {i}", "---", circle_size=56)
            self.sensors.append(c)
            sensor_layout.addWidget(c)
        sensor_layout.addStretch()
        left_layout.addWidget(sensor_row)

        left_layout.addWidget(self._divider())

        # Row 3: SPI, UART, direction, servo
        lower_row = QWidget()
        lower_layout = QHBoxLayout(lower_row)
        lower_layout.setSpacing(30)
        lower_layout.addStretch()
        self.spi_status   = StatusCircle("SPI",       "---", circle_size=44)
        self.uart_status  = StatusCircle("UART",      "---", circle_size=44)
        self.direction    = StatusCircle("DIRECTION", "---", circle_size=44)
        self.servo        = StatusCircle("SERVO",     "---", circle_size=44)
        for w in (self.spi_status, self.uart_status, self.direction, self.servo):
            lower_layout.addWidget(w)
        lower_layout.addStretch()
        left_layout.addWidget(lower_row)

        left_layout.addStretch()
        root.addWidget(left, stretch=3)

        # Right side: event log
        log_panel = QWidget()
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 0, 0, 0)

        log_title = QLabel("EVENT LOG")
        log_title.setStyleSheet(
            "color: #FFFFFF; font-size: 12pt; font-weight: bold; "
            "letter-spacing: 2px; padding-bottom: 6px;"
        )
        log_layout.addWidget(log_title)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(
            "background: #0A0A0A; color: #D0D0D0; border: 1px solid #333; "
            "font-family: monospace; font-size: 9pt; padding: 8px;"
        )
        log_layout.addWidget(self.log_view)

        root.addWidget(log_panel, stretch=2)

    def _divider(self):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #222; background: #222; max-height: 1px;")
        return line

    # ---------- Serial handling ----------
    def _toggle_pause(self):
        self.is_paused = not getattr(self, 'is_paused', False)
        if self.is_paused:
            self.pause_btn.setText("Resume UI")
            self.pause_btn.setStyleSheet("background: #5A0000; color: #FFFFFF; padding: 6px 14px; border: 1px solid #FF3232; border-radius: 4px;")
        else:
            self.pause_btn.setText("Pause UI")
            self.pause_btn.setStyleSheet("background: #202020; color: #FFFFFF; padding: 6px 14px; border: 1px solid #444; border-radius: 4px;")

    def _connect(self):
        if self.reader and self.reader.isRunning():
            self.reader.stop()
            self.reader.wait(500)

        self.reader = SerialReader(SERIAL_PORT, BAUD_RATE)
        self.reader.line_received.connect(self._on_line)
        self.reader.connection_changed.connect(self._on_connection_changed)
        self.reader.start()

    def _on_connection_changed(self, connected, message):
        self._log(message)
        if connected:
            self.conn_label.setText(f"{SERIAL_PORT} @ {BAUD_RATE}   •   Connected")
            self.conn_label.setStyleSheet("color: #00A8FF; font-size: 10pt;")
        else:
            self.conn_label.setText(f"{SERIAL_PORT} @ {BAUD_RATE}   •   {message}")
            self.conn_label.setStyleSheet("color: #FF3232; font-size: 10pt;")

    def _on_line(self, line):
        now = time.time()

        # Status line: BLACKPILL=...,BLUEPILL=...,HB=...
        status = parse_status(line)
        if status:
            self.last_status_time = now

            black = status["BLACKPILL"] == "ONLINE"
            blue  = status["BLUEPILL"]  == "ONLINE"
            hb    = status.get("HB", "?")

            self.black_pill.set_state(
                StatusCircle.STATE_OK    if black else StatusCircle.STATE_FAULT,
                "ONLINE" if black else "OFFLINE",
            )
            self.blue_pill.set_state(
                StatusCircle.STATE_OK    if blue else StatusCircle.STATE_FAULT,
                "ONLINE" if blue else "OFFLINE",
            )
            self.uart_status.set_state(
                StatusCircle.STATE_OK, "OK"
            )
            self._log(f"STATUS  HB={hb}  BLUE={'ONLINE' if blue else 'OFFLINE'}")
            return

        # Thermal line: THERMAL,S1=...,S2=...,S3=...,DIR=...,SERVO=...,SPI=...
        thermal = parse_thermal(line)
        if thermal:
            self.last_thermal_time = now

            for i, key in enumerate(("S1", "S2", "S3")):
                value = thermal.get(key, "---")
                self.sensors[i].set_state(
                    StatusCircle.STATE_OK, value
                )

            self.spi_status.set_state(
                StatusCircle.STATE_OK if thermal.get("SPI") == "OK"
                else StatusCircle.STATE_FAULT,
                thermal.get("SPI", "---"),
            )
            self.direction.set_state(
                StatusCircle.STATE_OK, direction_label(thermal.get("DIR", "---"))
            )
            self.servo.set_state(
                StatusCircle.STATE_OK, thermal.get("SERVO", "---")
            )

            self._log(
                f"THERMAL  S1={thermal.get('S1')} S2={thermal.get('S2')} "
                f"S3={thermal.get('S3')} DIR={thermal.get('DIR')} "
                f"SRV={thermal.get('SERVO')}"
            )
            return

        # Unknown line — log once so operator can spot malformed data
        self._log(f"RAW  {line[:80]}")

    def _check_stale(self):
        now = time.time()

        if now - self.last_status_time > STALE_TIMEOUT:
            self.black_pill.set_state(StatusCircle.STATE_UNKNOWN, "STALE")
            self.blue_pill.set_state(StatusCircle.STATE_UNKNOWN,  "STALE")
            self.uart_status.set_state(StatusCircle.STATE_UNKNOWN, "---")

        if now - self.last_thermal_time > STALE_TIMEOUT:
            for s in self.sensors:
                s.set_state(StatusCircle.STATE_UNKNOWN, "---")
            self.spi_status.set_state(StatusCircle.STATE_UNKNOWN, "---")
            self.direction.set_state(StatusCircle.STATE_UNKNOWN,  "---")
            self.servo.set_state(StatusCircle.STATE_UNKNOWN,      "---")

    # ---------- Logging ----------
    def _log(self, message):
        # Write to file ALWAYS, even if UI is paused
        stamp = datetime.now().strftime("%H:%M:%S")
        try:
            with open(LOG_PATH, "a") as f:
                f.write(f"{datetime.now().isoformat()}  {message}\n")
        except Exception:
            pass
            
        # Only update UI if not paused
        if not getattr(self, 'is_paused', False):
            text = f"[{stamp}] {message}"
            self.log_view.append(text)
            # Auto-scroll to bottom
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())

    # ---------- Shutdown ----------
    def closeEvent(self, event):
        if self.reader:
            self.reader.stop()
            self.reader.wait(1000)
        event.accept()


# ---------------------------------------------------------------------
#  Entry point
# ---------------------------------------------------------------------
def main():
    app = QApplication(sys.argv)
    window = Dashboard()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
