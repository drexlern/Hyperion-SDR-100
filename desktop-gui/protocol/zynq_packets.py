import struct

import numpy as np

# Default UDP Ports (Zynq <-> Windows Shack PC)
ZYNQ_TELEMETRY_PORT = 50001  # Zynq -> PC (FFT spectrum + S-meter)
ZYNQ_CONTROL_PORT = 50002    # PC -> Zynq (VFO, Mode, Filter, DSP, PTT)

# Magic Identifiers (4-byte ASCII signatures)
MAGIC_TELEMETRY = b"HYP1"
MAGIC_CONTROL = b"HYPC"

FFT_BINS = 512

# Mode & AGC Lookup Tables for Compact 1-Byte Wire Encoding
MODE_TO_ID: dict[str, int] = {
    "LSB": 0,
    "USB": 1,
    "CW": 2,
    "AM": 3,
    "FM": 4,
    "DIG": 5,
}
ID_TO_MODE: dict[int, str] = {v: k for k, v in MODE_TO_ID.items()}

AGC_TO_ID: dict[str, int] = {
    "OFF": 0,
    "SLOW": 1,
    "MED": 2,
    "FAST": 3,
}
ID_TO_AGC: dict[int, str] = {v: k for k, v in AGC_TO_ID.items()}

# Status Flag Bitmasks
FLAG_TX_ACTIVE = 1 << 0
FLAG_NB_ENABLED = 1 << 1

# ---------------------------------------------------------------------------
# 1. Zynq -> PC Telemetry Packet (Header = 28 bytes + 512 * 4 = 2,076 bytes)
# Layout (< = little-endian, C-struct compatible):
#   4s : magic ("HYP1")
#   I  : sequence number (uint32)
#   d  : center VFO frequency in Hz (float64)
#   f  : span in Hz (float32)
#   f  : S-meter level in dBm (float32)
#   B  : mode_id (uint8)
#   B  : flags (uint8: bit0 = tx_active)
#   H  : bin_count (uint16, 512)
# ---------------------------------------------------------------------------
TELEMETRY_HEADER_STRUCT = struct.Struct("<4sIdffBBH")
TELEMETRY_PACKET_SIZE = TELEMETRY_HEADER_STRUCT.size + (FFT_BINS * 4)


def pack_telemetry_packet(
    seq: int,
    vfo_hz: float,
    span_hz: float,
    s_meter_dbm: float,
    mode: str,
    tx_active: bool,
    fft_bins: np.ndarray,
) -> bytes:
    """Packs a Zynq FFT + S-meter telemetry frame into a binary UDP datagram."""
    if fft_bins.shape != (FFT_BINS,):
        raise ValueError(f"Expected {FFT_BINS} FFT bins, got {fft_bins.shape}")

    mode_id = MODE_TO_ID.get(mode, 1)
    flags = FLAG_TX_ACTIVE if tx_active else 0
    header = TELEMETRY_HEADER_STRUCT.pack(
        MAGIC_TELEMETRY,
        seq & 0xFFFFFFFF,
        float(vfo_hz),
        float(span_hz),
        float(s_meter_dbm),
        mode_id,
        flags,
        FFT_BINS,
    )
    payload = np.ascontiguousarray(fft_bins, dtype="<f4").tobytes()
    return header + payload


def unpack_telemetry_packet(
    data: bytes,
) -> tuple[int, float, float, float, str, bool, np.ndarray] | None:
    """Unpacks a Zynq telemetry UDP datagram. Returns None if malformed."""
    if len(data) != TELEMETRY_PACKET_SIZE:
        return None

    magic, seq, vfo_hz, span_hz, s_meter_dbm, mode_id, flags, bin_count = (
        TELEMETRY_HEADER_STRUCT.unpack_from(data, 0)
    )
    if magic != MAGIC_TELEMETRY or bin_count != FFT_BINS:
        return None

    fft_array = np.frombuffer(
        data, dtype="<f4", count=FFT_BINS, offset=TELEMETRY_HEADER_STRUCT.size
    ).copy()
    mode_str = ID_TO_MODE.get(mode_id, "USB")
    tx_active = bool(flags & FLAG_TX_ACTIVE)
    return seq, vfo_hz, span_hz, s_meter_dbm, mode_str, tx_active, fft_array


# ---------------------------------------------------------------------------
# 2. PC -> Zynq Control Packet (Fixed 32 bytes)
# Layout (< = little-endian):
#   4s : magic ("HYPC")
#   I  : sequence number (uint32)
#   d  : target VFO frequency in Hz (float64)
#   H  : filter bandwidth in Hz (uint16)
#   B  : mode_id (uint8)
#   B  : agc_id (uint8)
#   B  : dnr_level (uint8, 0..5)
#   B  : flags (uint8: bit0 = tx_active, bit1 = noise_blanker)
#   f  : rf_gain_db (float32)
#   f  : af_gain_pct (float32)
#   H  : reserved / padding (uint16)
# ---------------------------------------------------------------------------
CONTROL_PACKET_STRUCT = struct.Struct("<4sIdHBBBBffH")


def pack_control_packet(
    seq: int,
    vfo_mhz: float,
    mode: str,
    filter_bw_hz: int,
    rf_gain: float,
    af_gain: float,
    agc_mode: str,
    noise_blanker: bool,
    dnr_level: int,
    tx_active: bool,
) -> bytes:
    """Packs current GUI transceiver/DSP state into a 32-byte Zynq UDP control packet."""
    flags = 0
    if tx_active:
        flags |= FLAG_TX_ACTIVE
    if noise_blanker:
        flags |= FLAG_NB_ENABLED

    return CONTROL_PACKET_STRUCT.pack(
        MAGIC_CONTROL,
        seq & 0xFFFFFFFF,
        float(vfo_mhz * 1_000_000.0),
        max(100, min(65535, int(filter_bw_hz))),
        MODE_TO_ID.get(mode, 1),
        AGC_TO_ID.get(agc_mode, 3),
        max(0, min(5, int(dnr_level))),
        flags,
        float(rf_gain),
        float(af_gain),
        0,
    )


def unpack_control_packet(data: bytes) -> dict[str, float | int | str | bool] | None:
    """Unpacks a 32-byte PC control datagram (used by sim_zynq.py and Zynq C reference)."""
    if len(data) != CONTROL_PACKET_STRUCT.size:
        return None

    (
        magic,
        seq,
        vfo_hz,
        filter_bw_hz,
        mode_id,
        agc_id,
        dnr_level,
        flags,
        rf_gain,
        af_gain,
        _,
    ) = CONTROL_PACKET_STRUCT.unpack(data)

    if magic != MAGIC_CONTROL:
        return None

    return {
        "seq": seq,
        "vfo_mhz": vfo_hz / 1_000_000.0,
        "filter_bw_hz": filter_bw_hz,
        "mode": ID_TO_MODE.get(mode_id, "USB"),
        "agc_mode": ID_TO_AGC.get(agc_id, "FAST"),
        "dnr_level": dnr_level,
        "tx_active": bool(flags & FLAG_TX_ACTIVE),
        "noise_blanker": bool(flags & FLAG_NB_ENABLED),
        "rf_gain": rf_gain,
        "af_gain": af_gain,
    }
# --- Append to protocol/zynq_packets.py ---

ZYNQ_RX_AUDIO_PORT = 50003   # Zynq -> PC (24 kHz mono int16 PCM, 10 ms frames)
ZYNQ_TX_AUDIO_PORT = 50004   # PC -> Zynq (24 kHz mono int16 PCM mic / digital TX)
ZYNQ_CW_PORT = 50005         # PC -> Zynq (CW keyer WPM, sidetone, text, paddle events)

MAGIC_AUDIO = b"HYPA"
MAGIC_CW = b"HYPW"

AUDIO_SAMPLE_RATE = 24000
AUDIO_FRAME_SAMPLES = 240    # 10 ms @ 24 kHz
AUDIO_BYTES_PER_FRAME = AUDIO_FRAME_SAMPLES * 2

CW_CMD_CONFIG = 0
CW_CMD_SEND_TEXT = 1
CW_CMD_ABORT = 2
CW_CMD_KEY_DOWN = 3
CW_CMD_KEY_UP = 4

# ---------------------------------------------------------------------------
# 3. Audio PCM Packet (12-byte header + 480-byte int16 payload = 492 bytes)
# Layout (< = little-endian):
#   4s : magic ("HYPA")
#   I  : sequence number (uint32)
#   H  : sample_rate_hz (uint16, 24000)
#   H  : sample_count (uint16, 240)
# ---------------------------------------------------------------------------
AUDIO_HEADER_STRUCT = struct.Struct("<4sIHH")
AUDIO_PACKET_SIZE = AUDIO_HEADER_STRUCT.size + AUDIO_BYTES_PER_FRAME


def pack_audio_packet(
    seq: int,
    pcm_samples: np.ndarray,
    sample_rate: int = AUDIO_SAMPLE_RATE,
) -> bytes:
    """Packs 240 mono int16 PCM samples (10 ms) into a 492-byte UDP packet."""
    samples = np.asarray(pcm_samples, dtype="<i2")
    if samples.shape != (AUDIO_FRAME_SAMPLES,):
        raise ValueError(f"Expected {AUDIO_FRAME_SAMPLES} PCM samples, got {samples.shape}")

    header = AUDIO_HEADER_STRUCT.pack(
        MAGIC_AUDIO,
        seq & 0xFFFFFFFF,
        sample_rate,
        AUDIO_FRAME_SAMPLES,
    )
    return header + samples.tobytes()


def unpack_audio_packet(data: bytes) -> tuple[int, int, np.ndarray] | None:
    """Unpacks a Zynq/PC PCM audio datagram. Returns (seq, sample_rate, int16_array)."""
    if len(data) != AUDIO_PACKET_SIZE:
        return None

    magic, seq, sample_rate, sample_count = AUDIO_HEADER_STRUCT.unpack_from(data, 0)
    if magic != MAGIC_AUDIO or sample_count != AUDIO_FRAME_SAMPLES:
        return None

    pcm = np.frombuffer(
        data, dtype="<i2", count=AUDIO_FRAME_SAMPLES, offset=AUDIO_HEADER_STRUCT.size
    ).copy()
    return seq, sample_rate, pcm


# ---------------------------------------------------------------------------
# 4. CW Keyer Packet (16-byte header + up to 64-byte ASCII text payload)
# Layout (< = little-endian):
#   4s : magic ("HYPW")
#   I  : sequence number (uint32)
#   B  : cmd_id (0=CONFIG, 1=SEND_TEXT, 2=ABORT, 3=KEY_DOWN, 4=KEY_UP)
#   B  : wpm (uint8, 5..60)
#   H  : sidetone_hz (uint16, 300..1200)
#   H  : duration_ms (uint16, optional timed element)
#   H  : text_len (uint16, 0..64)
# ---------------------------------------------------------------------------
CW_HEADER_STRUCT = struct.Struct("<4sIBBHHH")
MAX_CW_TEXT_BYTES = 64


def pack_cw_packet(
    seq: int,
    cmd_id: int,
    wpm: int = 20,
    sidetone_hz: int = 650,
    duration_ms: int = 0,
    text: str = "",
) -> bytes:
    """Packs a CW keyer command or ASCII message buffer for Zynq hardware keying."""
    encoded = text.encode("ascii", errors="ignore")[:MAX_CW_TEXT_BYTES]
    header = CW_HEADER_STRUCT.pack(
        MAGIC_CW,
        seq & 0xFFFFFFFF,
        cmd_id & 0xFF,
        max(5, min(60, int(wpm))),
        max(300, min(1200, int(sidetone_hz))),
        max(0, min(65535, int(duration_ms))),
        len(encoded),
    )
    return header + encoded


def unpack_cw_packet(data: bytes) -> dict[str, int | str] | None:
    """Unpacks a CW keyer UDP datagram."""
    if len(data) < CW_HEADER_STRUCT.size:
        return None

    magic, seq, cmd_id, wpm, sidetone_hz, duration_ms, text_len = (
        CW_HEADER_STRUCT.unpack_from(data, 0)
    )
    if magic != MAGIC_CW or len(data) < CW_HEADER_STRUCT.size + text_len:
        return None

    text_bytes = data[CW_HEADER_STRUCT.size : CW_HEADER_STRUCT.size + text_len]
    return {
        "seq": seq,
        "cmd_id": cmd_id,
        "wpm": wpm,
        "sidetone_hz": sidetone_hz,
        "duration_ms": duration_ms,
        "text": text_bytes.decode("ascii", errors="ignore"),
    }