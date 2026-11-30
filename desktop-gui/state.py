import time
from dataclasses import dataclass, field

import numpy as np
from hardware.atu_serial import AtuSerialWorker
from hardware.cat_server import CatSerialServer
from hardware.rigctld_server import RigctldTcpServer
from hardware.zynq_audio import ZynqAudioAndCwWorker
from hardware.zynq_link import ZynqUdpWorker

HF_BANDS = [
    ("160m", 1.840),
    ("80m", 3.573),
    ("60m", 5.357),
    ("40m", 7.074),
    ("30m", 10.136),
    ("20m", 14.074),
    ("17m", 18.100),
    ("15m", 21.074),
    ("12m", 24.915),
    ("10m", 28.074),
]

MODES = ["LSB", "USB", "CW", "AM", "FM", "DIG"]
MODE_DEFAULT_BW = {
    "LSB": 2400,
    "USB": 2400,
    "CW": 500,
    "AM": 6000,
    "FM": 12000,
    "DIG": 3000,
}

AGC_MODES = ["OFF", "SLOW", "MED", "FAST"]
STEP_OPTIONS = [("100Hz", 0.1), ("500Hz", 0.5), ("1kHz", 1.0), ("5kHz", 5.0)]
BW_OPTIONS = [("500Hz", 500), ("1.8k", 1800), ("2.4k", 2400), ("3.0k", 3000), ("6.0k", 6000)]

L_VALUES = ["0.05u", "0.10u", "0.22u", "0.45u", "1.0u", "2.2u", "4.5u"]
C_VALUES = ["10p", "22p", "47p", "100p", "220p", "470p", "1000p"]


@dataclass
class RadioState:
    # VFO & Receiver State
    vfo_mhz: float = 14.074000
    step_khz: float = 1.0
    mode: str = "USB"
    filter_bw_hz: int = 2400
    rf_gain: float = 40.0
    af_gain: float = 65.0
    s_meter_dbm: float = -73.0

    # Receiver DSP Controls (Zynq ARM / FPGA)
    agc_mode: str = "FAST"
    noise_blanker: bool = False
    dnr_level: int = 1
    peak_hold_enabled: bool = True

    zynq_ip: str = "127.0.0.1"

    # Audio & CW Keyer State (Zynq UDP 50003-50005)
    audio_enabled: bool = True
    audio_out_device: int = -1
    audio_in_device: int = -1
    cw_wpm: int = 20
    cw_sidetone_hz: int = 650
    cw_text_buffer: str = "CQ CQ DE HYPERION K"
    cw_manual_key_down: bool = False

    # TX & Safety Watchdog State
    tx_active: bool = False
    tx_start_time: float = 0.0
    tx_timeout_sec: float = 180.0
    fwd_power_w: float = 0.0
    ref_power_w: float = 0.0
    swr: float = 1.0

    # 7x7 ATU Shift Register Bitmasks (U4 = L-bank + K16, U5 = C-bank + K17)
    u4_l_mask: int = 0x00
    u5_c_mask: int = 0x00
    atu_tuning: bool = False

    # Dockable / Floating Window Visibility Flags
    win_vfo_bar: bool = True
    win_panadapter: bool = True
    win_tuning_atu: bool = True
    win_atu_debug: bool = False
    win_dsp: bool = True
    win_zynq: bool = True
    win_cw: bool = True
    win_cat_bridge: bool = True

    # Spectrum & Waterfall Buffers (120 rows x 512 frequency bins)
    fft_bins: int = 512
    waterfall_rows: int = 120
    waterfall_data: np.ndarray = field(
        default_factory=lambda: np.full((120, 512), -120.0, dtype=np.float32)
    )
    peak_hold_data: np.ndarray = field(
        default_factory=lambda: np.full(512, -135.0, dtype=np.float32)
    )


state = RadioState()
atu_link = AtuSerialWorker(state)
cat_server = CatSerialServer(state, atu_link)
rigctld_server = RigctldTcpServer(state, atu_link)
zynq_link = ZynqUdpWorker(state, zynq_ip=state.zynq_ip)
zynq_audio = ZynqAudioAndCwWorker(state, zynq_ip=state.zynq_ip)
_last_peak_vfo_mhz = state.vfo_mhz


def get_filter_edges_mhz() -> tuple[float, float]:
    """Calculates low and high passband edges (MHz) around VFO based on operating mode."""
    bw_mhz = state.filter_bw_hz / 1_000_000.0
    if state.mode == "USB":
        return state.vfo_mhz + 0.0002, state.vfo_mhz + 0.0002 + bw_mhz
    if state.mode == "LSB":
        return state.vfo_mhz - 0.0002 - bw_mhz, state.vfo_mhz - 0.0002
    half_bw = bw_mhz / 2.0
    return state.vfo_mhz - half_bw, state.vfo_mhz + half_bw


def set_vfo_snapped(target_mhz: float):
    """Clamps VFO to 1.8-30.0 MHz, snaps to active tuning step, and syncs ATU memory."""
    clamped = max(1.800, min(30.000, target_mhz))
    step_mhz = state.step_khz / 1000.0
    state.vfo_mhz = round(clamped / step_mhz) * step_mhz
    atu_link.on_vfo_changed(state.vfo_mhz)


def update_telemetry() -> tuple[np.ndarray, np.ndarray]:
    """Pulls live Zynq UDP FFT frames if online, otherwise generates local placeholder spectrum."""
    global _last_peak_vfo_mhz

    live_frame = zynq_link.get_latest_frame()
    if live_frame is not None:
        spectrum, span_hz = live_frame
        span_mhz = span_hz / 1_000_000.0
        freqs = np.linspace(
            state.vfo_mhz - span_mhz / 2.0,
            state.vfo_mhz + span_mhz / 2.0,
            state.fft_bins,
            dtype=np.float32,
        )
    else:
        span_mhz = 0.150
        freqs = np.linspace(
            state.vfo_mhz - span_mhz / 2.0,
            state.vfo_mhz + span_mhz / 2.0,
            state.fft_bins,
            dtype=np.float32,
        )
        noise = -118.0 + np.random.normal(0, 2.2, size=state.fft_bins).astype(np.float32)
        sig_center = 48.0 * np.exp(-((freqs - state.vfo_mhz) ** 2) / (2 * 0.0012**2))
        sig_offset = 35.0 * np.exp(-((freqs - (state.vfo_mhz + 0.028)) ** 2) / (2 * 0.0008**2))
        spectrum = (noise + sig_center + sig_offset).astype(np.float32)
        state.s_meter_dbm = float(np.max(spectrum[248:264]))

    # Update waterfall ring buffer & decaying peak-hold curve
    state.waterfall_data = np.roll(state.waterfall_data, 1, axis=0)
    state.waterfall_data[0, :] = spectrum

    if abs(state.vfo_mhz - _last_peak_vfo_mhz) > 1e-6:
        state.peak_hold_data = spectrum.copy()
        _last_peak_vfo_mhz = state.vfo_mhz
    else:
        state.peak_hold_data = np.maximum(state.peak_hold_data - 0.18, spectrum)

    # Enforce 3-minute Parsec safety TX timeout
    if state.tx_active and (time.time() - state.tx_start_time) >= state.tx_timeout_sec:
        state.tx_active = False

    # Simulate SWR/power only when physical ESP32-C3 serial link is disconnected
    if not atu_link.connected:
        if state.tx_active:
            state.fwd_power_w = 98.5 + np.random.uniform(-1.0, 1.0)
            state.ref_power_w = 1.2 + np.random.uniform(-0.2, 0.2)
            rho = np.sqrt(state.ref_power_w / max(state.fwd_power_w, 0.1))
            state.swr = (1.0 + rho) / max(1.0 - rho, 0.01)
        else:
            state.fwd_power_w = 0.0
            state.ref_power_w = 0.0
            state.swr = 1.0

    return freqs, spectrum