

# Safety-Prioritized Thermal Tracking System
### A Dual-MCU, Bare-Metal Embedded System with Linux Monitoring

![Embedded C](https://img.shields.io/badge/C-00599C?style=for-the-badge&logo=c&logoColor=white)
![STM32](https://img.shields.io/badge/STM32-03234B?style=for-the-badge&logo=stmicroelectronics&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/PySide6-41CD52?style=for-the-badge&logo=qt&logoColor=white)
![Raspberry Pi](https://img.shields.io/badge/Raspberry%20Pi-A22846?style=for-the-badge&logo=raspberry-pi&logoColor=white)

## 📖 Project Overview

This project is a **fault-tolerant, safety-critical thermal tracking system** designed to detect and track heat sources using IR sensors and servo motors. 

What makes this project unique is its **tri-node architecture**. Rather than relying on a single board, the system is divided by responsibility to ensure safety and real-time performance:
1. **Real-Time Core (Blue Pill):** Bare-metal sensor acquisition, filtering, and servo control.
2. **Safety & Communication Bridge (Black Pill):** Validates data using CRC, monitors heartbeats, and acts as a UART gateway.
3. **Linux Monitoring (Raspberry Pi 5):** A PySide6 graphical dashboard for live telemetry, fault display, and structured data logging.

---

## 🏗️ System Architecture

```text
       [ IR Sensor 1, 2, 3 ]
                │
                ▼
┌────────────────────────────────┐
│   BLUE PILL (STM32F103C8T6)    │
│   - Bare-metal ADC Acquisition │
│   - Rolling Average Filtering  │
│   - Servo PWM Control          │
│   - SPI Slave (Frame Generator)│
└───────────────┬────────────────┘
                │ SPI (16-byte Frame + CRC-8)
                ▼
┌────────────────────────────────┐
│   BLACK PILL (STM32F411xE)     │
│   - SPI Master (Polling)       │
│   - Heartbeat Validation       │
│   - System Status Monitor      │
│   - USART2 Transmitter         │
└───────────────┬────────────────┘
                │ UART (115200 Baud, ASCII)
                ▼
┌────────────────────────────────┐
│   RASPBERRY PI 5 (Linux)       │
│   - PySide6 GUI Dashboard      │
│   - Real-time Fault Display    │
│   - Time-stamped Event Logging │
└────────────────────────────────┘
```

---

## 🛡️ Safety & Fault-Tolerant Design

This system was engineered with safety as the primary requirement.

| Failure Mode | System Behavior |
| :--- | :--- |
| **1 Sensor Fails** | System continues tracking using the remaining 2 sensors. |
| **2+ Sensors Fail** | System enters a safe state, centers the servos, and alerts the Linux UI. |
| **SPI Communication Loss** | Black Pill detects heartbeat timeout (100ms) and alerts the UI. |
| **Data Corruption** | All SPI frames are validated using an **8-bit CRC**. Bad frames are discarded. |
| **Power Drop / Brownout** | MCUs restart automatically; Pi UI detects the break and greys out data. |

---

## 🔌 Hardware Pin Assignments

### 1. Blue Pill ↔ Black Pill (SPI Connection)
| Function | Blue Pill | Black Pill |
| :--- | :--- | :--- |
| **CS / NSS** | PB12 | PB12 |
| **SCK** | PB13 | PB13 |
| **MISO** | PB14 | PB14 |
| **MOSI** | PB15 | PB15 |
| **GND** | GND | GND (Common) |

### 2. Black Pill ↔ Raspberry Pi (UART Connection)
| Black Pill | Raspberry Pi (Physical Pin) | Signal |
| :--- | :--- | :--- |
| **PA2** (USART2 TX) | **Pin 10** (GPIO15 / RXD0) | Data to Pi |
| **GND** | **Pin 6** (GND) | Common Ground |

*Note: Do NOT connect the Blue Pill directly to the Pi. The Black Pill is the UART bridge.*

### 3. Sensor & Servo Pins (Blue Pill)
- **IR Sensors:** PA0, PA1, PA2 (ADC1)
- **Servos:** PA6, PA7, PB0 (TIM3 PWM)

---

## 📡 SPI Protocol & Telemetry Format

The Blue Pill sends a strict **16-byte frame** to the Black Pill, protected by a CRC-8 (polynomial 0x07).

| Byte | Field | Description |
| :--- | :--- | :--- |
| 0 | **SYNC** | Always `0xAA` |
| 1 | **SEQ** | Rolling sequence counter (0-255) |
| 2-3 | **Sensor 1** | 16-bit ADC reading |
| 4-5 | **Sensor 2** | 16-bit ADC reading |
| 6-7 | **Sensor 3** | 16-bit ADC reading |
| 8-9 | **Servo** | Servo position (1000-2000 µs) |
| 10 | **Direction** | 0=NONE, 1=TOP, 2=RIGHT, 3=LEFT |
| 11 | **Status** | Bitmask of system health flags |
| 12-14 | Reserved | Always `0x00` |
| 15 | **CRC-8** | Checksum of bytes 0-14 |

The Black Pill translates this into readable ASCII for the Pi:
- `BLACKPILL=ONLINE,BLUEPILL=ONLINE,HB=42`
- `THERMAL,S1=1200,S2=1300,S3=1400,DIR=LEFT,SERVO=1500,SPI=OK`

---

## 💻 Toolchain & Build Environment

This project was developed entirely from the command line (no IDEs used for core application development).

- **Compiler:** `arm-none-eabi-gcc`
- **Build System:** `CMake` (cross-compilation)
- **Debugger:** `GDB` + `OpenOCD` (via ST-Link V2)
- **Hardware Config:** STM32CubeMX (used *only* for initial linker scripts and header files)

---

## 🚀 Setup & Deployment (Raspberry Pi)

### 1. Pi 5 UART Configuration
The Raspberry Pi 5 routes UART differently than older models. Add this to `/boot/firmware/config.txt`:
```ini
[all]
enable_uart=1
```
Reboot (`sudo reboot`) and verify the mapping:
```bash
ls -l /dev/serial0 # Should point to ttyAMA0
```

### 2. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install PySide6 pyserial
```

### 3. Run the Dashboard
```bash
python3 app/main.py
```

### 4. File Logging
The Pi automatically records raw telemetry into date-separated folders:
```text
logs/
└── 2026-12-03/
    ├── run_14-30-15.log
    └── run_15-05-22.log
```

---

## 🛠️ Technical Highlights (For Recruiters)
- **Bare-Metal Firmware:** The Blue Pill SPI slave and Black Pill SPI master are written entirely with direct register access (no HAL for peripherals).
- **Inter-Processor Communication:** Designed a custom, CRC-protected SPI framing protocol.
- **Multi-Threaded UI:** Uses `QThread` in Python to read UART data without freezing the PySide6 GUI.
- **Fault Injection Testing:** Tested by physically unplugging sensors and SPI wires to verify fallback states and UI alerts.
- **Clean Architecture:** Strict separation of concerns (Sensors -> MCUs -> Dashboard).