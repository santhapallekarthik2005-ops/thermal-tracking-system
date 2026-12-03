#!/usr/bin/env python3
"""Simple live dashboard for the Thermal Tracking System.

UART input expected:
BLACKPILL=ONLINE,BLUEPILL=ONLINE,HB=12
THERMAL,S1=1200,S2=1300,S3=1400,DIR=LEFT,SERVO=1000,SPI=OK

The SPI link is between the STM32 boards. This Raspberry Pi program reads
the Black Pill's UART output and displays the SPI status reported by it.
The current Black Pill firmware sends status only; full THERMAL telemetry
must be added to its firmware before live sensor values will appear.
"""

import sys
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QGridLayout, QFrame, QTextEdit,
    QLineEdit, QMessageBox
)

try:
    import serial
except ImportError:
    serial = None

PORT_DEFAULT = "/dev/serial0"
BAUD = 115200
LOG_PATH = Path.home() / "thermal_tracking_system" / "logs" / "system_live.log"

BLACK = "#000000"
WHITE = "#FFFFFF"
BLUE = "#65D9FF"
RED = "#FF3030"
GREY = "#999999"


class SerialReader(QThread):
    """Read UART text lines without blocking the graphical interface."""
    received = Signal(str)
    status = Signal(bool, str)

    def __init__(self, port):
        super().__init__()
        self.port = port
        self.running = True

    def run(self):
        if serial is None:
            self.status.emit(False, "pyserial is not installed")
            return
        try:
            with serial.Serial(self.port, BAUD, timeout=0.5) as uart:
                self.status.emit(True, "Connected to " + self.port)
                while self.running:
                    data = uart.readline()
                    if data:
                        self.received.emit(data.decode("utf-8", errors="replace").strip())
        except Exception as error:
            self.status.emit(False, str(error))

    def stop(self):
        self.running = False
        self.wait(1500)


class StatusCircle(QWidget):
    """White-filled circle with its component name underneath."""

    def __init__(self, name):
        super().__init__()
        self.name = name

        self.circle = QLabel()
        self.circle.setFixedSize(82, 82)

        self.label = QLabel(name)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setMinimumWidth(120)

        self.value_label = QLabel("ADC: --")
        self.value_label.setAlignment(Qt.AlignCenter)

        self.info_label = QLabel("STATUS: UNKNOWN")
        self.info_label.setAlignment(Qt.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)
        layout.addWidget(self.circle, alignment=Qt.AlignCenter)
        layout.addWidget(self.label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.info_label)

        self.set_state("UNKNOWN")

    def set_reading(self, value):
        self.value_label.setText(f"ADC: {value}")

    def set_info(self, information):
        self.info_label.setText(information)

    def set_state(self, state):
        if state == "OK":
            outline, text = BLUE, WHITE
        elif state == "FAULT":
            outline, text = RED, RED
        else:
            outline, text = GREY, WHITE

        self.circle.setStyleSheet(
            f"background: {WHITE}; border: 2px solid {outline}; "
            "border-radius: 41px;"
        )
        self.label.setStyleSheet(
            f"color: {text}; font-size: 15px;"
        )


class Dashboard(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Thermal Tracking System")
        self.resize(1200, 720)
        self.reader = None
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.make_ui()
        self.log("Dashboard started.")

    def make_ui(self):
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {BLACK}; color: {WHITE}; }}
            QFrame#board, QFrame#logs {{ background: {BLACK}; border: 2px solid {BLUE}; }}
            QLineEdit {{ background: #101010; color: white; border: 1px solid {BLUE}; padding: 6px; }}
            QPushButton {{ background: #101010; color: white; border: 1px solid {BLUE}; padding: 7px; }}
            QTextEdit {{ background: black; color: white; border: none; font-family: monospace; }}
        """)

        base = QWidget()
        self.setCentralWidget(base)

        outer = QHBoxLayout(base)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(18)

        board = QFrame()
        board.setObjectName("board")

        grid = QGridLayout(board)
        grid.setContentsMargins(20, 20, 20, 20)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(24)

        # Six-column grid gives all three rows balanced alignment.
        for col in range(6):
            grid.setColumnStretch(col, 1)

        title = QLabel("THERMAL TRACKING SYSTEM")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 21px;")
        grid.addWidget(title, 0, 0, 1, 6)

        self.parts = {}

        positions = {
            "BLUE PILL":  (1, 1),
            "BLACK PILL": (1, 3),
            "SENSOR 1":   (2, 0),
            "SENSOR 2":   (2, 2),
            "SENSOR 3":   (2, 4),
            "UART":       (3, 1),
            "SPI":        (3, 3),
        }

        for name, (r, c) in positions.items():
            part = StatusCircle(name)
            self.parts[name] = part
            grid.addWidget(
                part, r, c, 1, 2,
                alignment=Qt.AlignCenter
            )

        # Keep the rows visually separated.
        grid.setRowStretch(1, 2)
        grid.setRowStretch(2, 2)
        grid.setRowStretch(3, 2)

        self.readings = QLabel(
            "S1: --       S2: --       S3: --\n"
            "DIRECTION: --       SERVO: -- us"
        )
        self.readings.setAlignment(Qt.AlignCenter)
        self.readings.setStyleSheet("font-size: 15px; padding: 8px;")
        grid.addWidget(self.readings, 4, 0, 1, 6)

        controls = QHBoxLayout()

        self.port = QLineEdit(PORT_DEFAULT)
        self.port.setMaximumWidth(190)

        self.connect_button = QPushButton("CONNECT")
        self.disconnect_button = QPushButton("DISCONNECT")
        self.disconnect_button.setEnabled(False)

        self.connect_button.clicked.connect(self.connect_uart)
        self.disconnect_button.clicked.connect(self.disconnect_uart)

        controls.addWidget(QLabel("UART PORT:"))
        controls.addWidget(self.port)
        controls.addWidget(self.connect_button)
        controls.addWidget(self.disconnect_button)

        grid.addLayout(controls, 5, 0, 1, 6)

        self.uart_text = QLabel("UART: DISCONNECTED")
        self.uart_text.setAlignment(Qt.AlignCenter)
        grid.addWidget(self.uart_text, 6, 0, 1, 6)

        log_frame = QFrame()
        log_frame.setObjectName("logs")

        log_layout = QVBoxLayout(log_frame)

        log_title = QLabel("LOGGING")
        log_title.setAlignment(Qt.AlignCenter)
        log_title.setStyleSheet("font-size: 19px;")
        log_layout.addWidget(log_title)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        log_layout.addWidget(self.log_box)

        clear = QPushButton("CLEAR DISPLAY")
        clear.clicked.connect(self.log_box.clear)
        log_layout.addWidget(clear)

        outer.addWidget(board, 3)
        outer.addWidget(log_frame, 1)

    def connect_uart(self):
        if self.reader and self.reader.isRunning():
            return
        port_name = self.port.text().strip()
        if not port_name:
            QMessageBox.warning(self, "UART", "Enter a UART device path.")
            return
        self.reader = SerialReader(port_name)
        self.reader.received.connect(self.handle_line)
        self.reader.status.connect(self.connection_status)
        self.reader.start()
        self.connect_button.setEnabled(False)
        self.disconnect_button.setEnabled(True)
        self.log(f"Opening {port_name} at {BAUD} baud.")

    def disconnect_uart(self):
        if self.reader:
            self.reader.stop()
            self.reader = None
        self.parts["UART"].set_state("UNKNOWN")
        self.uart_text.setText("UART: DISCONNECTED")
        self.connect_button.setEnabled(True)
        self.disconnect_button.setEnabled(False)
        self.log("UART disconnected.")

    def connection_status(self, connected, message):
        if connected:
            self.parts["UART"].set_state("OK")
            self.uart_text.setText("UART: CONNECTED")
            self.uart_text.setStyleSheet(f"color: {BLUE};")
        else:
            self.parts["UART"].set_state("FAULT")
            self.uart_text.setText("UART: FAULT / DISCONNECTED")
            self.uart_text.setStyleSheet(f"color: {RED};")
            self.connect_button.setEnabled(True)
            self.disconnect_button.setEnabled(False)
        self.log(message)

    @staticmethod
    def fields_from(line):
        result = {}
        for item in line.split(","):
            if "=" in item:
                key, value = item.split("=", 1)
                result[key.strip().upper()] = value.strip()
        return result

    def handle_line(self, line):
        self.log("RX: " + line)

        # Current Black Pill status line.
        if line.startswith("BLACKPILL="):
            data = self.fields_from(line)
            self.parts["BLACK PILL"].set_state(
                "OK" if data.get("BLACKPILL", "").upper() == "ONLINE" else "FAULT"
            )
            self.parts["BLUE PILL"].set_state(
                "OK" if data.get("BLUEPILL", "").upper() == "ONLINE" else "FAULT"
            )
            if data.get("SPI", "").upper() == "OK":
                self.parts["SPI"].set_state("OK")
            elif data.get("SPI", "").upper() == "FAULT":
                self.parts["SPI"].set_state("FAULT")
            return

        # Planned full sensor telemetry line from Black Pill.
        if line.startswith("THERMAL,"):
            data = self.fields_from(line[len("THERMAL,"):])
            self.update_telemetry(data)
            return

        # Optional fault line, for example: FAULT=SENSOR2
        if line.startswith("FAULT="):
            name = line.split("=", 1)[1].strip().upper().replace(" ", "")
            aliases = {"SENSOR1": "SENSOR 1", "SENSOR2": "SENSOR 2",
                       "SENSOR3": "SENSOR 3", "BLUEPILL": "BLUE PILL",
                       "BLACKPILL": "BLACK PILL"}
            name = aliases.get(name, name)
            if name in self.parts:
                self.parts[name].set_state("FAULT")
            self.log("FAULT: " + name)
            return

        self.log("Message format not recognized.")

    def update_telemetry(self, data):
        values = []
        for number in range(1, 4):
            key = f"S{number}"
            try:
                value = int(data[key])
                if value < 0 or value > 4095:
                    raise ValueError
                values.append(str(value))
                self.parts[f"SENSOR {number}"].set_reading(value)
                self.parts[f"SENSOR {number}"].set_info("STATUS: NORMAL")
                self.parts[f"SENSOR {number}"].set_state("OK")
            except (KeyError, ValueError):
                values.append("--")
                self.parts[f"SENSOR {number}"].set_reading("--")
                self.parts[f"SENSOR {number}"].set_info("STATUS: FAULT")
                self.parts[f"SENSOR {number}"].set_state("FAULT")
                self.log(f"FAULT: invalid {key} reading.")

        direction = data.get("DIR", "UNKNOWN")
        servo = data.get("SERVO", "--")
        spi = data.get("SPI", "").upper()
        if spi in ("OK", "ONLINE", "1"):
            self.parts["SPI"].set_state("OK")
        elif spi in ("FAULT", "OFFLINE", "0"):
            self.parts["SPI"].set_state("FAULT")

        self.readings.setText(
            f"S1: {values[0]}       S2: {values[1]}       S3: {values[2]}\n"
            f"DIRECTION: {direction}       SERVO: {servo} us"
        )

    def log(self, message):
        line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
        self.log_box.append(line)
        try:
            with LOG_PATH.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError:
            pass

    def closeEvent(self, event):
        if self.reader:
            self.reader.stop()
        event.accept()


def main():
    app = QApplication(sys.argv)
    window = Dashboard()
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
