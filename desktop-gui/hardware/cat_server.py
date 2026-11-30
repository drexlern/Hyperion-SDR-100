import contextlib
import threading
import time

import serial
import serial.tools.list_ports

# Kenwood TS-2000 Mode Codes <-> Hyperion SDR-100 Modes
MODE_TO_KENWOOD = {
    "LSB": "1",
    "USB": "2",
    "CW": "3",
    "FM": "4",
    "AM": "5",
    "DIG": "9",  # FSK-R / PKTUSB (used by Nexus, WSJT-X, and Fldigi for digital modes)
}

KENWOOD_TO_MODE = {
    "1": "LSB",
    "2": "USB",
    "3": "CW",
    "4": "FM",
    "5": "AM",
    "6": "DIG",
    "7": "CW",
    "9": "DIG",
}


class CatSerialServer:
    """Emulates a Kenwood TS-2000 CAT interface over a com0com virtual serial port."""

    def __init__(self, radio_state, atu_link):
        self.state = radio_state
        self.atu_link = atu_link
        self._ser: serial.Serial | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

        self.connected = False
        self.port_name = ""
        self.baudrate = 38400
        self.status_msg = "CAT Offline"
        self.last_cmd = "None"
        self.last_error = ""
        self.rts_ptt_enabled = True
        self.dtr_ptt_enabled = False
        self._hw_ptt_active = False

    def list_available_ports(self) -> list[str]:
        ports = serial.tools.list_ports.comports()
        return [p.device for p in ports]

    def connect(self, port: str, baudrate: int = 38400):
        self.disconnect()
        self.last_error = ""
        try:
            self._ser = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.05,
                write_timeout=0.2,
            )
            self.port_name = port
            self.baudrate = baudrate
            self.connected = True
            self.status_msg = f"CAT Active ({port} @ {baudrate})"
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._worker_loop, daemon=True)
            self._thread.start()
        except (serial.SerialException, OSError) as exc:
            self.connected = False
            self.status_msg = "CAT Offline"
            self.last_error = f"CAT Error: {exc}"

    def disconnect(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

        if self._ser:
            with contextlib.suppress(serial.SerialException, OSError):
                self._ser.close()
            self._ser = None

        if self._hw_ptt_active:
            self._set_tx(False)
            self._hw_ptt_active = False

        self.connected = False
        self.status_msg = "CAT Offline"

    def _set_tx(self, active: bool):
        if active and not self.state.tx_active:
            self.state.tx_active = True
            self.state.tx_start_time = time.time()
        elif not active and self.state.tx_active:
            self.state.tx_active = False

    def _worker_loop(self):
        rx_buf = ""
        while not self._stop_event.is_set():
            ser = self._ser
            if ser is None or not ser.is_open:
                break

            try:
                # 1. Check hardware RTS / DTR lines (used by N3FJP, WSJT-X, Fldigi for PTT)
                hw_ptt = False
                if self.rts_ptt_enabled and ser.cts:
                    hw_ptt = True
                if self.dtr_ptt_enabled and ser.dsr:
                    hw_ptt = True

                if hw_ptt != self._hw_ptt_active:
                    self._hw_ptt_active = hw_ptt
                    self._set_tx(hw_ptt)

                # 2. Read incoming ASCII CAT commands ending with ';'
                waiting = ser.in_waiting
                if waiting > 0:
                    chunk = ser.read(waiting).decode("ascii", errors="ignore")
                    rx_buf += chunk

                    while ";" in rx_buf:
                        cmd, rx_buf = rx_buf.split(";", 1)
                        cmd = cmd.strip().upper()
                        if cmd:
                            self.last_cmd = f"{cmd};"
                            reply = self._process_command(cmd)
                            if reply:
                                with self._lock:
                                    ser.write(reply.encode("ascii"))
                else:
                    time.sleep(0.01)

            except (serial.SerialException, OSError) as exc:
                self.last_error = f"CAT Link Lost: {exc}"
                self.connected = False
                self.status_msg = "CAT Offline"
                break

    def _format_freq_hz(self) -> str:
        hz = int(round(self.state.vfo_mhz * 1_000_000))
        return f"{hz:011d}"

    def _format_if_response(self) -> str:
        """Builds the 38-character Kenwood IF (Information) status frame."""
        freq_str = self._format_freq_hz()
        rit_xit = "+00000"
        rit_on = "0"
        xit_on = "0"
        mem_ch = "000"
        tx_flag = "1" if self.state.tx_active else "0"
        mode_code = MODE_TO_KENWOOD.get(self.state.mode, "2")
        vfo_num = "0"
        scan_st = "0"
        split_st = "0"
        tone_st = "0"
        tone_num = "00"
        return (
            f"IF{freq_str}     {rit_xit}{rit_on}{xit_on}"
            f"{mem_ch}{tx_flag}{mode_code}{vfo_num}{scan_st}{split_st}{tone_st}{tone_num} ;"
        )

    def _process_command(self, cmd: str) -> str:
        # Radio Identification (TS-2000 = 019)
        if cmd == "ID":
            return "ID019;"

        # Auto Information (AI0 / AI1 / AI2)
        if cmd.startswith("AI"):
            return "AI0;" if len(cmd) == 2 else ""

        # VFO A Frequency Read / Set (FA00014074000;)
        if cmd.startswith("FA"):
            if len(cmd) == 2:
                return f"FA{self._format_freq_hz()};"
            if len(cmd) >= 13 and cmd[2:13].isdigit():
                new_mhz = int(cmd[2:13]) / 1_000_000.0
                if 1.800 <= new_mhz <= 30.000:
                    self.state.vfo_mhz = new_mhz
                    self.atu_link.on_vfo_changed(new_mhz)
            return ""

        # VFO B Frequency Read / Set
        if cmd.startswith("FB"):
            return f"FB{self._format_freq_hz()};" if len(cmd) == 2 else ""

        # Operating Mode Read / Set (MD1;=LSB, MD2;=USB, MD3;=CW, MD6;/MD9;=DIG/PKTUSB)
        if cmd.startswith("MD"):
            if len(cmd) == 2:
                code = MODE_TO_KENWOOD.get(self.state.mode, "2")
                return f"MD{code};"
            if len(cmd) >= 3 and cmd[2] in KENWOOD_TO_MODE:
                self.state.mode = KENWOOD_TO_MODE[cmd[2]]
            return ""

        # Data Mode Toggle (DA0; = Off, DA1; = Data Mode On — sent by Hamlib PKTUSB)
        if cmd.startswith("DA"):
            if len(cmd) == 2:
                return "DA1;" if self.state.mode == "DIG" else "DA0;"
            if cmd == "DA1":
                self.state.mode = "DIG"
            elif cmd == "DA0" and self.state.mode == "DIG":
                self.state.mode = "USB"
            return ""

        # Filter Width Read / Set (FW0000; .. FW3000;)
        if cmd.startswith("FW"):
            if len(cmd) == 2:
                return f"FW{self.state.filter_bw_hz:04d};"
            if len(cmd) >= 6 and cmd[2:6].isdigit():
                bw = int(cmd[2:6])
                if 100 <= bw <= 15000:
                    self.state.filter_bw_hz = bw
            return ""

        # Comprehensive Rig Status Frame (used heavily by Nexus, WSJT-X, N3FJP, OmniRig)
        if cmd == "IF":
            return self._format_if_response()

        # Transmit / PTT On (TX; or TX0; or TX1;)
        if cmd.startswith("TX"):
            self._set_tx(True)
            return ""

        # Receive / PTT Off (RX;)
        if cmd == "RX":
            self._set_tx(False)
            return ""

        # S-Meter Readout (SM00000; to SM00030;)
        if cmd.startswith("SM"):
            s_val = int(round(max(0.0, min(30.0, (self.state.s_meter_dbm + 127.0) / 94.0 * 30.0))))
            return f"SM0{s_val:04d};"

        # AF Gain (AG0xxx; 000..255)
        if cmd.startswith("AG0"):
            if len(cmd) == 3:
                val = int(round(self.state.af_gain / 100.0 * 255.0))
                return f"AG0{val:03d};"
            if len(cmd) >= 6 and cmd[3:6].isdigit():
                self.state.af_gain = max(0.0, min(100.0, int(cmd[3:6]) / 255.0 * 100.0))
            return ""

        # RF Gain (RGxxx; 000..255)
        if cmd.startswith("RG"):
            if len(cmd) == 2:
                val = int(round(self.state.rf_gain / 60.0 * 255.0))
                return f"RG{val:03d};"
            if len(cmd) >= 5 and cmd[2:5].isdigit():
                self.state.rf_gain = max(0.0, min(60.0, int(cmd[2:5]) / 255.0 * 60.0))
            return ""

        # Output Power Level (PC100; = 100W)
        if cmd.startswith("PC"):
            return "PC100;" if len(cmd) == 2 else ""

        # Squelch Level (SQ0000;)
        if cmd.startswith("SQ0"):
            return "SQ0000;" if len(cmd) == 3 else ""

        # Meter Function Select (RM1; = SWR)
        if cmd.startswith("RM"):
            return "RM10000;" if len(cmd) == 2 else ""

        # Active VFO / Power State Queries
        if cmd == "FR":
            return "FR0;"
        if cmd == "FT":
            return "FT0;"
        if cmd == "PS":
            return "PS1;"
        if cmd == "EX":
            return "EX00000000;"

        return ""