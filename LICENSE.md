# Third-Party Attributions & Dependency Ledger

Hyperion SDR-100 builds upon classic amateur radio engineering topologies, open-source software libraries, and standard transceiver control protocols. All PCB schematics, layouts, firmware, and application code in this repository are original works created for this project.

---

## 1. Hardware Circuit Topologies & EDA Libraries (`/hardware-atu`)

| Subsystem / Component | Reference / Source | License / IP Status | Notes & Compliance |
| :--- | :--- | :--- | :--- |
| **7×7 Binary L-Network ATU Topology** | Classic Binary Switched L-Network / N7DDC ATU-100 Topology | Public Domain / Open Hardware | Original 100W schematic and PCB layout drawn from scratch in KiCad. |
| **Tandem Match Directional Coupler** | Classic Stockton / Tandem Match SWR Bridge | Public Domain | 10:1 turns ratio on Fair-Rite BN43-202 binocular cores with 1N5711 peak detectors. |
| **KiCad Schematic & Footprint Libraries** | KiCad EDA Built-in Libraries | CC-BY-SA 4.0 (with KiCad Library Exception) | KiCad's library exception permits unrestricted manufacturing, distribution, and licensing of derivative PCBs. |
| **XIAO ESP32-C3 Footprint** | Seeed Studio OPL KiCad Library (`XIAO-ESP32-C3-DIP`) | MIT License | Used for physical footprint dimensions of the Seeed Studio XIAO ESP32-C3 module. |
| **Discrete ICs, Relays & Passives** | Texas Instruments (`TPIC6B595N`), STMicroelectronics (`L7805CV`), Espressif (`ESP32-C3`), Omron (`G2RL-1-DC12`, `G2RL-2-DC12`), Murata (`1kV C0G/NP0`), Micrometals (`T68-2`), Fair-Rite (`BN43-202`) | Standard Commercial Datasheets | Standard datasheet application circuits implemented in custom hardware designs. |

---

## 2. Desktop GUI Software Dependencies (`/desktop-gui`)

| Library / Runtime | Role in Project | License | Obligations & Notes |
| :--- | :--- | :--- | :--- |
| **Dear ImGui Bundle (`imgui-bundle`)** | 60 FPS OpenGL docking GUI, `imgui_knobs` dials, and `ImPlot` spectrum/waterfall plots | MIT License | Wraps C++ Dear ImGui (Omar Cornut) and ImPlot (Evan Pezent). Retain copyright and permission notices in distributions. |
| **NumPy (`numpy`)** | Array math, FFT magnitude processing, and packed binary buffer parsing | BSD 3-Clause License | Retain BSD copyright notice and disclaimer in distributions. |
| **pySerial (`pyserial`)** | USB Serial communication with the ESP32-C3 ATU and virtual COM port CAT bridge | BSD 3-Clause License | Retain BSD copyright notice and disclaimer in distributions. |
| **python-sounddevice (`sounddevice`)** | Low-latency PCM RX/TX audio routing and local CW sidetone generation | MIT License | Python wrapper for the PortAudio cross-platform audio I/O library (MIT). |
| **Python 3.12 / 3.13** | Core desktop control head runtime language | PSF License | Retain PSF copyright notice if bundling the Python runtime. |

---

## 3. Embedded Firmware Dependencies (`/firmware-esp32c3`)

| Library / Framework | Role in Project | License | Obligations & Notes |
| :--- | :--- | :--- | :--- |
| **Arduino-ESP32 Core (`espressif32`)** | Hardware `SPI`, `Preferences` (NVS flash memory), ADC sampling, and USB-CDC serial | LGPL-2.1 / Apache 2.0 | Standard Espressif Arduino core via PlatformIO. |

---

## 4. Interoperability Protocols & External Tools (Not Bundled)

* **Hamlib (`rigctld` TCP Protocol, Port 4532):** `desktop-gui/hardware/rigctld_server.py` implements an independent, clean-room Python TCP listener compatible with Hamlib's `NET rigctl` text command wire protocol (`f/F`, `m/M`, `t/T`, `v/V`, `\dump_state`) so external logging and digital mode software can control Hyperion SDR-100 without linking GPL code.
* **Kenwood TS-2000 ASCII CAT Protocol:** `desktop-gui/hardware/cat_server.py` implements an independent serial parser for standard Kenwood CAT commands (`FA`, `FB`, `MD`, `DA`, `IF`, `TX`, `RX`, `SM0`, `FW`, `AG0`, `RG`, `PC`) over `com0com` virtual COM ports.
* **Third-Party Amateur Radio & Shack Utilities:** Compatible with **Nexus** (`kd9taw/Nexus`), **WSJT-X**, **GridTracker**, **N3FJP**, **Fldigi**, **com0com**, **VB-Audio Virtual Cable**, and **Parsec** as external user-installed applications.