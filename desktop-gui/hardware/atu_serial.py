import json
import queue
import threading
import time
from contextlib import suppress
from pathlib import Path

import serial
import serial.tools.list_ports


class AtuSerialWorker:
    """Background pyserial worker + 25 kHz frequency-memory table for the 7x7 ATU."""

    BIN_KHZ = 25

    def __init__(self, state, baudrate: int = 115200, memory_file: str = "atu_memory.json"):
        self.state = state
        self.baudrate = baudrate
        self.port_name: str | None = None
        self.ser: serial.Serial | None = None

        self.connected = False
        self.status_msg = "Disconnected (Simulated)"
        self.last_error = ""
        self.memory_badge = "No Memory"

        self._cmd_queue: queue.Queue[str] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._last_sent_bin_khz: int = -1
        self._last_freq_send_ts: float = 0.0
        self._mem_path = Path(memory_file)
        self._memory_table: dict[str, dict[str, int | float]] = self._load_local_memory()

    @staticmethod
    def list_available_ports() -> list[str]:
        """Returns sorted list of available COM / tty serial port device names."""
        ports = serial.tools.list_ports.comports()
        return sorted([p.device for p in ports])

    @classmethod
    def freq_to_bin_khz(cls, vfo_mhz: float) -> int:
        freq_khz = round(vfo_mhz * 1000.0)
        return (freq_khz // cls.BIN_KHZ) * cls.BIN_KHZ

    def _load_local_memory(self) -> dict[str, dict[str, int | float]]:
        if self._mem_path.exists():
            with suppress(OSError, json.JSONDecodeError):
                return json.loads(self._mem_path.read_text(encoding="utf-8"))
        return {}

    def _save_local_memory(self):
        with suppress(OSError):
            self._mem_path.write_text(
                json.dumps(self._memory_table, indent=2, sort_keys=True),
                encoding="utf-8",
            )

    def record_match(self, vfo_mhz: float, u4_mask: int, u5_mask: int, swr: float = 1.0):
        """Stores U4/U5 masks in the 25 kHz frequency table."""
        bin_key = str(self.freq_to_bin_khz(vfo_mhz))
        self._memory_table[bin_key] = {
            "u4": u4_mask & 0xFF,
            "u5": u5_mask & 0xFF,
            "swr": round(swr, 2),
        }
        self._save_local_memory()
        self.memory_badge = f"Saved ({bin_key} kHz)"

    def lookup_match(self, vfo_mhz: float) -> tuple[int, int, str] | None:
        """Finds exact 25 kHz bin or nearest neighbor within +/- 100 kHz."""
        center_bin = self.freq_to_bin_khz(vfo_mhz)
        for offset in (0, -25, 25, -50, 50, -75, 75, -100, 100):
            candidate = str(center_bin + offset)
            if candidate in self._memory_table:
                entry = self._memory_table[candidate]
                return int(entry["u4"]), int(entry["u5"]), candidate
        return None

    def clear_all_memories(self):
        """Clears both PC JSON table and ESP32 NVS flash table."""
        self._memory_table.clear()
        self._save_local_memory()
        self.memory_badge = "Memories Cleared"
        if self.connected:
            self._cmd_queue.put("MEMCLEAR\n")

    def on_vfo_changed(self, vfo_mhz: float):
        """Called from UI loop when VFO moves; recalls memory on new 25 kHz bins."""
        bin_khz = self.freq_to_bin_khz(vfo_mhz)
        if bin_khz == self._last_sent_bin_khz:
            return

        now = time.time()
        if (now - self._last_freq_send_ts) < 0.15:
            return

        self._last_sent_bin_khz = bin_khz
        self._last_freq_send_ts = now

        if self.connected:
            self._cmd_queue.put(f"FREQ {vfo_mhz:.6f}\n")
        else:
            # Simulated mode: recall directly from local atu_memory.json
            hit = self.lookup_match(vfo_mhz)
            if hit:
                u4, u5, matched_bin = hit
                self.state.u4_l_mask = u4
                self.state.u5_c_mask = u5
                self.memory_badge = f"Recalled ({matched_bin} kHz)"
            else:
                self.memory_badge = f"No Memory ({bin_khz} kHz)"

    def connect(self, port_name: str):
        """Starts the background serial worker connected to `port_name`."""
        self.disconnect()
        self.port_name = port_name
        self.last_error = ""
        self._last_sent_bin_khz = -1
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="AtuSerialThread", daemon=True
        )
        self._thread.start()

    def disconnect(self):
        """Stops the background serial thread and closes the COM port cleanly."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._close_port()
        self.connected = False
        self.status_msg = "Disconnected (Simulated)"

    def send_relays(self, u4_mask: int, u5_mask: int):
        """Queues a direct relay bitmask update and records it for the active VFO bin."""
        self.record_match(self.state.vfo_mhz, u4_mask, u5_mask, self.state.swr)
        if self.connected:
            self._cmd_queue.put(f"SET {u4_mask & 0xFF:02X} {u5_mask & 0xFF:02X}\n")

    def trigger_tune(self):
        """Queues an automatic SWR match cycle: TUNE."""
        if self.connected:
            self.last_error = ""
            self._cmd_queue.put("TUNE\n")

    def set_bypass(self):
        """Queues a full tuner bypass command: BYPASS."""
        if self.connected:
            self.last_error = ""
            self._cmd_queue.put("BYPASS\n")

    def _close_port(self):
        if self.ser:
            with suppress(serial.SerialException, OSError):
                self.ser.close()
            self.ser = None

    def _run_loop(self):
        try:
            self.ser = serial.Serial(
                port=self.port_name,
                baudrate=self.baudrate,
                timeout=0.05,
                write_timeout=0.2,
            )
            time.sleep(0.25)
            self.ser.reset_input_buffer()
            self.ser.write(b"PING\n")
            self.ser.write(f"FREQ {self.state.vfo_mhz:.6f}\n".encode("ascii"))

            self.connected = True
            self.status_msg = f"Connected ({self.port_name})"
        except (serial.SerialException, OSError, ValueError) as exc:
            self.connected = False
            self.last_error = f"Open failed: {exc}"
            self.status_msg = "Connection Error"
            return

        while not self._stop_event.is_set():
            try:
                while not self._cmd_queue.empty():
                    cmd = self._cmd_queue.get_nowait()
                    self.ser.write(cmd.encode("ascii"))

                raw_line = self.ser.readline()
                if raw_line:
                    line = raw_line.decode("ascii", errors="ignore").strip()
                    if line:
                        self._parse_line(line)

            except (serial.SerialException, OSError) as exc:
                self.last_error = f"Serial lost: {exc}"
                break
            except ValueError as exc:
                self.last_error = f"Parse error: {exc}"

        self._close_port()
        self.connected = False
        self.status_msg = "Disconnected (Simulated)"

    def _parse_line(self, line: str):
        if line.startswith("TEL:"):
            parts = line[4:].split(",")
            if len(parts) == 6:
                self.state.fwd_power_w = float(parts[0])
                self.state.ref_power_w = float(parts[1])
                self.state.swr = float(parts[2])
                self.state.u4_l_mask = int(parts[3], 16)
                self.state.u5_c_mask = int(parts[4], 16)
                self.state.atu_tuning = parts[5] == "1"

        elif line.startswith("TUNED:"):
            self.state.atu_tuning = False
            self.last_error = ""
            src = "SWEEP"
            for token in line[6:].split(","):
                if token.startswith("U4="):
                    self.state.u4_l_mask = int(token[3:], 16)
                elif token.startswith("U5="):
                    self.state.u5_c_mask = int(token[3:], 16)
                elif token.startswith("SWR="):
                    self.state.swr = float(token[4:])
                elif token.startswith("SRC="):
                    src = token[4:]
            self.record_match(
                self.state.vfo_mhz, self.state.u4_l_mask, self.state.u5_c_mask, self.state.swr
            )
            self.memory_badge = f"Matched via {src} (SWR {self.state.swr:.2f})"

        elif line.startswith("MEM:RECALLED,"):
            parts = line.split(",")
            if len(parts) >= 4:
                self.memory_badge = f"NVS Recall ({parts[1]} kHz)"

        elif line.startswith("ERR:"):
            self.state.atu_tuning = False
            err_code = line[4:]
            friendly = {
                "LOW_PWR": "Tune aborted: Carrier < 3W",
                "HIGH_PWR_PROTECT": "Tune blocked: RF > 25W (reduce power)",
                "TX_DROPPED": "Tune aborted: RF carrier dropped",
            }
            self.last_error = friendly.get(err_code, f"ATU Error: {err_code}")

        elif line.startswith("PONG:"):
            self.status_msg = f"Online: {line[5:]} ({self.port_name})"