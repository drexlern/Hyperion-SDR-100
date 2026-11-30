import collections
import socket
import threading
from contextlib import suppress

import numpy as np
from protocol.zynq_packets import (
    AUDIO_FRAME_SAMPLES,
    AUDIO_PACKET_SIZE,
    AUDIO_SAMPLE_RATE,
    CW_CMD_ABORT,
    CW_CMD_CONFIG,
    CW_CMD_KEY_DOWN,
    CW_CMD_KEY_UP,
    CW_CMD_SEND_TEXT,
    ZYNQ_CW_PORT,
    ZYNQ_RX_AUDIO_PORT,
    ZYNQ_TX_AUDIO_PORT,
    pack_audio_packet,
    pack_cw_packet,
    unpack_audio_packet,
)

try:
    import sounddevice as sd  # type: ignore[import-not-found]
except ImportError:
    sd = None


class ZynqAudioAndCwWorker:
    """Manages low-latency Zynq PCM audio I/O and hardware CW keyer UDP commands."""

    MAX_JITTER_FRAMES = 8  # 80 ms max jitter buffer ceiling

    def __init__(
        self,
        state,
        zynq_ip: str = "127.0.0.1",
        rx_audio_port: int = ZYNQ_RX_AUDIO_PORT,
        tx_audio_port: int = ZYNQ_TX_AUDIO_PORT,
        cw_port: int = ZYNQ_CW_PORT,
    ):
        self.state = state
        self.zynq_ip = zynq_ip
        self.rx_audio_port = rx_audio_port
        self.tx_audio_port = tx_audio_port
        self.cw_port = cw_port

        self.audio_available = sd is not None
        self.audio_running = False
        self.audio_status = "Audio Idle" if sd else "Install sounddevice for PC audio"
        self.rx_audio_frames = 0
        self.tx_audio_frames = 0
        self.cw_packets_tx = 0

        self._rx_ring: collections.deque[np.ndarray] = collections.deque(
            maxlen=self.MAX_JITTER_FRAMES
        )
        self._ring_lock = threading.Lock()
        self._tx_seq = 0
        self._cw_seq = 0

        self._rx_sock: socket.socket | None = None
        self._tx_sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._rx_thread: threading.Thread | None = None
        self._out_stream = None
        self._in_stream = None

    @staticmethod
    def list_audio_devices() -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
        """Returns (output_devices, input_devices) as lists of (device_id, display_name)."""
        if sd is None:
            return [], []
        outputs: list[tuple[int, str]] = []
        inputs: list[tuple[int, str]] = []
        try:
            for idx, dev in enumerate(sd.query_devices()):
                label = f"[{idx}] {dev['name'][:34]}"
                if dev["max_output_channels"] > 0:
                    outputs.append((idx, label))
                if dev["max_input_channels"] > 0:
                    inputs.append((idx, label))
        except sd.PortAudioError:
            return [], []
        return outputs, inputs

    def start(self, zynq_ip: str | None = None):
        """Starts UDP audio sockets and PortAudio streams."""
        self.stop()
        if zynq_ip:
            self.zynq_ip = zynq_ip.strip()

        self._stop_event.clear()
        self._tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._rx_thread = threading.Thread(
            target=self._rx_udp_loop, name="ZynqAudioRxThread", daemon=True
        )
        self._rx_thread.start()

        if sd is not None and self.state.audio_enabled:
            self._open_sounddevice_streams()

    def stop(self):
        """Closes PortAudio streams and UDP audio sockets cleanly."""
        self._stop_event.set()
        self._close_sounddevice_streams()
        if self._rx_sock:
            with suppress(OSError):
                self._rx_sock.close()
        if self._tx_sock:
            with suppress(OSError):
                self._tx_sock.close()
        if self._rx_thread and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=1.0)
        self._rx_sock = None
        self._tx_sock = None
        self.audio_running = False
        self.audio_status = "Audio Stopped" if sd else "Install sounddevice for PC audio"

    def restart_audio_streams(self):
        """Re-opens PortAudio streams when user changes output/input device or toggle."""
        self._close_sounddevice_streams()
        if sd is not None and self.state.audio_enabled:
            self._open_sounddevice_streams()
        else:
            self.audio_running = False
            self.audio_status = "Audio Muted / Disabled"

    def _open_sounddevice_streams(self):
        if sd is None:
            return
        try:
            out_dev = self.state.audio_out_device if self.state.audio_out_device >= 0 else None
            in_dev = self.state.audio_in_device if self.state.audio_in_device >= 0 else None

            self._out_stream = sd.OutputStream(
                samplerate=AUDIO_SAMPLE_RATE,
                blocksize=AUDIO_FRAME_SAMPLES,
                device=out_dev,
                channels=1,
                dtype="int16",
                latency="low",
                callback=self._audio_out_callback,
            )
            self._out_stream.start()

            self._in_stream = sd.InputStream(
                samplerate=AUDIO_SAMPLE_RATE,
                blocksize=AUDIO_FRAME_SAMPLES,
                device=in_dev,
                channels=1,
                dtype="int16",
                latency="low",
                callback=self._audio_in_callback,
            )
            self._in_stream.start()
            self.audio_running = True
            self.audio_status = "24 kHz PCM Active (10 ms)"
        except (sd.PortAudioError, ValueError) as exc:
            self._close_sounddevice_streams()
            self.audio_running = False
            self.audio_status = f"Audio Device Error: {exc}"

    def _close_sounddevice_streams(self):
        for stream in (self._out_stream, self._in_stream):
            if stream is not None:
                with suppress(Exception):
                    stream.stop()
                    stream.close()
        self._out_stream = None
        self._in_stream = None

    def _audio_out_callback(self, outdata: np.ndarray, frames: int, _time_info, _status):
        with self._ring_lock:
            chunk = self._rx_ring.popleft() if self._rx_ring else None

        if chunk is None or len(chunk) != frames:
            outdata.fill(0)
            return

        gain = max(0.0, min(1.5, self.state.af_gain / 75.0))
        scaled = np.clip(chunk.astype(np.float32) * gain, -32768.0, 32767.0).astype(np.int16)
        outdata[:, 0] = scaled

    def _audio_in_callback(self, indata: np.ndarray, frames: int, _time_info, _status):
        if not self.state.tx_active or self._tx_sock is None or frames != AUDIO_FRAME_SAMPLES:
            return
        if self.state.mode == "CW":
            return  # CW uses dedicated timing packets instead of mic audio

        mono = np.ascontiguousarray(indata[:, 0], dtype="<i2")
        pkt = pack_audio_packet(self._tx_seq, mono, AUDIO_SAMPLE_RATE)
        with suppress(OSError):
            self._tx_sock.sendto(pkt, (self.zynq_ip, self.tx_audio_port))
        self._tx_seq += 1
        self.tx_audio_frames += 1

    def _rx_udp_loop(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.rx_audio_port))
            sock.settimeout(0.05)
            self._rx_sock = sock
        except OSError as exc:
            self.audio_status = f"Audio UDP Bind Error: {exc}"
            return

        while not self._stop_event.is_set():
            try:
                data, _ = sock.recvfrom(AUDIO_PACKET_SIZE + 32)
            except TimeoutError:
                continue
            except OSError:
                break

            parsed = unpack_audio_packet(data)
            if parsed is None:
                continue

            _seq, _rate, pcm = parsed
            with self._ring_lock:
                self._rx_ring.append(pcm)
            self.rx_audio_frames += 1

        with suppress(OSError):
            sock.close()

    # --- CW Keyer UDP Dispatch Helpers ---

    def _send_cw_raw(self, cmd_id: int, duration_ms: int = 0, text: str = ""):
        if self._tx_sock is None:
            return
        pkt = pack_cw_packet(
            seq=self._cw_seq,
            cmd_id=cmd_id,
            wpm=self.state.cw_wpm,
            sidetone_hz=self.state.cw_sidetone_hz,
            duration_ms=duration_ms,
            text=text,
        )
        with suppress(OSError):
            self._tx_sock.sendto(pkt, (self.zynq_ip, self.cw_port))
        self._cw_seq += 1
        self.cw_packets_tx += 1

    def sync_cw_config(self):
        self._send_cw_raw(CW_CMD_CONFIG)

    def send_cw_text(self, message: str):
        clean = message.strip().upper()
        if clean:
            self._send_cw_raw(CW_CMD_SEND_TEXT, text=clean)

    def abort_cw(self):
        self._send_cw_raw(CW_CMD_ABORT)

    def set_cw_key_down(self, key_down: bool):
        self._send_cw_raw(CW_CMD_KEY_DOWN if key_down else CW_CMD_KEY_UP)