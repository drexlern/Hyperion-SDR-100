import contextlib
import socket
import threading
import time

# Hamlib rigctld mode names <-> Hyperion SDR-100 modes
MODE_TO_HAMLIB = {
    "LSB": "LSB",
    "USB": "USB",
    "CW": "CW",
    "AM": "AM",
    "FM": "FM",
    "DIG": "PKTUSB",
}

HAMLIB_TO_MODE = {
    "LSB": "LSB",
    "USB": "USB",
    "CW": "CW",
    "CWR": "CW",
    "AM": "AM",
    "FM": "FM",
    "PKTUSB": "DIG",
    "PKTLSB": "DIG",
    "RTTY": "DIG",
    "RTTYR": "DIG",
}


class RigctldTcpServer:
    """Lightweight TCP server emulating Hamlib rigctld (port 4532) for Nexus, WSJT-X, and N3FJP."""

    def __init__(self, radio_state, atu_link):
        self.state = radio_state
        self.atu_link = atu_link
        self._srv_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

        self.running = False
        self.host = "127.0.0.1"
        self.port = 4532
        self.client_count = 0
        self.status_msg = "rigctld Stopped"
        self.last_cmd = "None"
        self.last_error = ""

    def start(self, host: str = "127.0.0.1", port: int = 4532):
        self.stop()
        self.last_error = ""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            sock.listen(5)
            sock.settimeout(0.25)

            self._srv_sock = sock
            self.host = host
            self.port = port
            self.running = True
            self.status_msg = f"rigctld Listening ({host}:{port})"
            self._stop_event.clear()

            self._thread = threading.Thread(target=self._accept_loop, daemon=True)
            self._thread.start()
        except OSError as exc:
            self.running = False
            self.status_msg = "rigctld Stopped"
            self.last_error = f"rigctld Bind Error: {exc}"

    def stop(self):
        self._stop_event.set()
        if self._srv_sock:
            with contextlib.suppress(OSError):
                self._srv_sock.close()
            self._srv_sock = None

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

        self.running = False
        self.client_count = 0
        self.status_msg = "rigctld Stopped"

    def _accept_loop(self):
        while not self._stop_event.is_set():
            srv = self._srv_sock
            if srv is None:
                break
            try:
                conn, _ = srv.accept()
                client_thread = threading.Thread(
                    target=self._handle_client, args=(conn,), daemon=True
                )
                client_thread.start()
            except TimeoutError:
                continue
            except OSError:
                break

    def _set_tx(self, active: bool):
        if active and not self.state.tx_active:
            self.state.tx_active = True
            self.state.tx_start_time = time.time()
        elif not active and self.state.tx_active:
            self.state.tx_active = False

    def _handle_client(self, conn: socket.socket):
        self.client_count += 1
        conn.settimeout(0.5)
        buf = ""
        try:
            while not self._stop_event.is_set():
                try:
                    data = conn.recv(1024)
                except TimeoutError:
                    continue
                if not data:
                    break

                buf += data.decode("ascii", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    if line.lower() == "q":
                        return
                    self.last_cmd = line
                    response = self._process_line(line)
                    if response:
                        conn.sendall(response.encode("ascii"))
        except OSError:
            pass
        finally:
            with contextlib.suppress(OSError):
                conn.close()
            self.client_count = max(0, self.client_count - 1)

    def _process_line(self, line: str) -> str:
        # Handle optional Hamlib extended response prefix ('+' or custom separator)
        prefix = ""
        if line.startswith("+"):
            prefix = "+"
            line = line[1:].strip()

        parts = line.split()
        cmd = parts[0]

        # Get Frequency (f / \get_freq)
        if cmd in ("f", "\\get_freq"):
            hz = round(self.state.vfo_mhz * 1_000_000)
            if prefix:
                return f"get_freq:\nFrequency: {hz}\nRPRT 0\n"
            return f"{hz}\n"

        # Set Frequency (F <hz> / \set_freq <hz>)
        if cmd in ("F", "\\set_freq") and len(parts) >= 2:
            try:
                new_mhz = float(parts[1]) / 1_000_000.0
                if 1.800 <= new_mhz <= 30.000:
                    self.state.vfo_mhz = new_mhz
                    self.atu_link.on_vfo_changed(new_mhz)
                return "RPRT 0\n"
            except ValueError:
                return "RPRT -1\n"

        # Get Mode & Passband (m / \get_mode)
        if cmd in ("m", "\\get_mode"):
            hl_mode = MODE_TO_HAMLIB.get(self.state.mode, "USB")
            if prefix:
                return f"get_mode:\nMode: {hl_mode}\nPassband: {self.state.filter_bw_hz}\nRPRT 0\n"
            return f"{hl_mode}\n{self.state.filter_bw_hz}\n"

        # Set Mode & Passband (M <mode> <passband> / \set_mode)
        if cmd in ("M", "\\set_mode") and len(parts) >= 2:
            req_mode = parts[1].upper()
            if req_mode in HAMLIB_TO_MODE:
                self.state.mode = HAMLIB_TO_MODE[req_mode]
            if len(parts) >= 3:
                try:
                    bw = int(parts[2])
                    if bw > 0:
                        self.state.filter_bw_hz = bw
                except ValueError:
                    pass
            return "RPRT 0\n"

        # Get PTT (t / \get_ptt)
        if cmd in ("t", "\\get_ptt"):
            val = "1" if self.state.tx_active else "0"
            if prefix:
                return f"get_ptt:\nPTT: {val}\nRPRT 0\n"
            return f"{val}\n"

        # Set PTT (T <0|1|2|3> / \set_ptt)
        if cmd in ("T", "\\set_ptt") and len(parts) >= 2:
            self._set_tx(parts[1] != "0")
            return "RPRT 0\n"

        # Get VFO (v / \get_vfo)
        if cmd in ("v", "\\get_vfo"):
            return "get_vfo:\nVFO: VFOA\nRPRT 0\n" if prefix else "VFOA\n"

        # Set VFO (V VFOA / \set_vfo)
        if cmd in ("V", "\\set_vfo"):
            return "RPRT 0\n"

        # Get Split VFO (s / \get_split_vfo)
        if cmd in ("s", "\\get_split_vfo"):
            return "get_split_vfo:\nSplit: 0\nTX VFO: VFOA\nRPRT 0\n" if prefix else "0\nVFOA\n"

        # Set Split VFO (S <0|1> <vfo> / \set_split_vfo)
        if cmd in ("S", "\\set_split_vfo"):
            return "RPRT 0\n"

        # Get Level (l STRENGTH / l RFPOWER / l SWR)
        if cmd in ("l", "\\get_level") and len(parts) >= 2:
            lvl = parts[1].upper()
            if lvl == "STRENGTH":
                # Hamlib STRENGTH is dB relative to S9 (-73 dBm = 0)
                rel_s9 = round(self.state.s_meter_dbm + 73.0)
                return f"get_level:\n{rel_s9}\nRPRT 0\n" if prefix else f"{rel_s9}\n"
            if lvl == "SWR":
                return f"get_level:\n{self.state.swr:.2f}\nRPRT 0\n" if prefix else f"{self.state.swr:.2f}\n"
            if lvl == "RFPOWER":
                norm_pwr = min(1.0, max(0.0, self.state.fwd_power_w / 100.0))
                return f"get_level:\n{norm_pwr:.2f}\nRPRT 0\n" if prefix else f"{norm_pwr:.2f}\n"
            return "0\n"

        # Hamlib Handshake & Capability Queries (used by Nexus / WSJT-X on connect)
        if cmd == "\\chk_vfo":
            return "0\n"
        if cmd == "\\get_powerstat":
            return "1\n"
        if cmd == "\\get_info":
            return "Hyperion SDR-100\n"
        if cmd == "\\dump_state":
            return (
                "1\n"
                "2\n"
                "0\n"
                "1800000.000000 30000000.000000 0x1ff -1 -1 0x10000003 0x3\n"
                "0 0 0 0 0 0 0\n"
                "1800000.000000 30000000.000000 0x1ff 5000 100000 0x10000003 0x3\n"
                "0 0 0 0 0 0 0\n"
                "0x1ff 1\n"
                "0 0\n"
                "0x1ff 2400\n"
                "0x1ff 500\n"
                "0x1ff 3000\n"
                "0 0\n"
                "9990\n"
                "9990\n"
                "10000\n"
                "0\n"
                "10\n"
                "10 20 30\n"
                "0x3effffff\n"
                "0x3effffff\n"
                "0x7fffffff\n"
                "0x7fffffff\n"
                "0x7fffffff\n"
                "0x7fffffff\n"
                "done\n"
            )

        return "RPRT 0\n"