import socket
import threading
import time
from contextlib import suppress

import numpy as np
from protocol.zynq_packets import (
    FFT_BINS,
    TELEMETRY_PACKET_SIZE,
    ZYNQ_CONTROL_PORT,
    ZYNQ_TELEMETRY_PORT,
    pack_control_packet,
    unpack_telemetry_packet,
)


class ZynqUdpWorker:
    """Background UDP telemetry receiver and CAT/DSP state sender for the Zynq-7000 SoC."""

    LINK_TIMEOUT_SEC = 1.5
    HEARTBEAT_INTERVAL_SEC = 0.20  # 5 Hz heartbeat + immediate push on state change

    def __init__(
        self,
        state,
        zynq_ip: str = "127.0.0.1",
        telemetry_port: int = ZYNQ_TELEMETRY_PORT,
        control_port: int = ZYNQ_CONTROL_PORT,
    ):
        self.state = state
        self.zynq_ip = zynq_ip
        self.telemetry_port = telemetry_port
        self.control_port = control_port

        self.connected = False
        self.status_msg = "Offline (Local Sim)"
        self.packets_rx = 0
        self.dropped_packets = 0
        self.fps_estimate = 0.0

        self._lock = threading.Lock()
        self._latest_spectrum: np.ndarray | None = None
        self._latest_span_hz: float = 150_000.0
        self._last_rx_ts: float = 0.0
        self._last_seq: int | None = None

        self._tx_seq = 0
        self._last_sent_sig: tuple | None = None
        self._last_send_ts: float = 0.0

        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, zynq_ip: str | None = None):
        """Starts or restarts the background UDP socket thread."""
        self.stop()
        if zynq_ip:
            self.zynq_ip = zynq_ip.strip()

        self._last_seq = None
        self._last_sent_sig = None
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ZynqUdpThread", daemon=True
        )
        self._thread.start()

    def stop(self):
        """Cleanly stops the UDP listener thread and closes the OS socket."""
        self._stop_event.set()
        if self._sock:
            with suppress(OSError):
                self._sock.close()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._sock = None
        self.connected = False
        self.status_msg = "Offline (Local Sim)"

    def get_latest_frame(self) -> tuple[np.ndarray, float] | None:
        """Returns the newest (spectrum_dbm, span_hz) from Zynq if link is active, else None."""
        now = time.time()
        with self._lock:
            if self._latest_spectrum is None or (now - self._last_rx_ts) > self.LINK_TIMEOUT_SEC:
                self.connected = False
                self.status_msg = f"Waiting for Zynq ({self.zynq_ip}:{self.telemetry_port})"
                return None

            self.connected = True
            self.status_msg = f"Live UDP ({self.zynq_ip} | {self.fps_estimate:.0f} FPS)"
            return self._latest_spectrum.copy(), self._latest_span_hz

    def _build_control_signature(self) -> tuple:
        return (
            round(self.state.vfo_mhz, 6),
            self.state.mode,
            self.state.filter_bw_hz,
            round(self.state.rf_gain, 1),
            round(self.state.af_gain, 1),
            self.state.agc_mode,
            self.state.noise_blanker,
            self.state.dnr_level,
            self.state.tx_active,
        )

    def _maybe_send_control(self, sock: socket.socket):
        now = time.time()
        sig = self._build_control_signature()
        if sig != self._last_sent_sig or (now - self._last_send_ts) >= self.HEARTBEAT_INTERVAL_SEC:
            pkt = pack_control_packet(
                seq=self._tx_seq,
                vfo_mhz=self.state.vfo_mhz,
                mode=self.state.mode,
                filter_bw_hz=self.state.filter_bw_hz,
                rf_gain=self.state.rf_gain,
                af_gain=self.state.af_gain,
                agc_mode=self.state.agc_mode,
                noise_blanker=self.state.noise_blanker,
                dnr_level=self.state.dnr_level,
                tx_active=self.state.tx_active,
            )
            with suppress(OSError):
                sock.sendto(pkt, (self.zynq_ip, self.control_port))
            self._tx_seq += 1
            self._last_sent_sig = sig
            self._last_send_ts = now

    def _run_loop(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.telemetry_port))
            sock.settimeout(0.02)  # 20 ms poll so control commands go out immediately
            self._sock = sock
        except OSError as exc:
            self.connected = False
            self.status_msg = f"UDP Bind Error: {exc}"
            return

        fps_window_start = time.time()
        fps_frame_count = 0

        while not self._stop_event.is_set():
            self._maybe_send_control(sock)

            try:
                data, _ = sock.recvfrom(TELEMETRY_PACKET_SIZE + 64)
            except TimeoutError:
                continue
            except OSError:
                break

            parsed = unpack_telemetry_packet(data)
            if parsed is None:
                continue

            seq, _vfo_hz, span_hz, s_meter_dbm, _mode, _tx_active, fft_array = parsed
            if fft_array.shape != (FFT_BINS,):
                continue

            now = time.time()
            fps_frame_count += 1
            elapsed = now - fps_window_start
            if elapsed >= 0.5:
                self.fps_estimate = fps_frame_count / elapsed
                fps_window_start = now
                fps_frame_count = 0

            with self._lock:
                if self._last_seq is not None and seq > (self._last_seq + 1):
                    self.dropped_packets += seq - (self._last_seq + 1)
                self._last_seq = seq
                self._latest_spectrum = fft_array
                self._latest_span_hz = span_hz
                self._last_rx_ts = now
                self.packets_rx += 1
                self.state.s_meter_dbm = float(s_meter_dbm)

        with suppress(OSError):
            sock.close()