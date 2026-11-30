import argparse
import math
import socket
import time
from contextlib import suppress

import numpy as np
from protocol.zynq_packets import (
    AUDIO_FRAME_SAMPLES,
    AUDIO_SAMPLE_RATE,
    CW_CMD_ABORT,
    CW_CMD_KEY_DOWN,
    CW_CMD_KEY_UP,
    CW_CMD_SEND_TEXT,
    FFT_BINS,
    ZYNQ_CONTROL_PORT,
    ZYNQ_CW_PORT,
    ZYNQ_RX_AUDIO_PORT,
    ZYNQ_TELEMETRY_PORT,
    ZYNQ_TX_AUDIO_PORT,
    pack_audio_packet,
    pack_telemetry_packet,
    unpack_control_packet,
    unpack_cw_packet,
)


def synthesize_hf_spectrum(
    freqs_mhz: np.ndarray,
    t_now: float,
    rf_gain: float,
    noise_blanker: bool,
    dnr_level: int,
    tx_active: bool,
) -> np.ndarray:
    """Generates realistic multi-signal HF spectrum bins in dBm."""
    rng = np.random.default_rng()

    # Base thermal + band noise floor shaped by RF gain and DNR smoothing
    dnr_drop = dnr_level * 2.4
    gain_offset = (rf_gain - 40.0) * 0.35
    noise_std = max(0.6, 2.3 - (dnr_level * 0.32))
    spectrum = (-118.0 + gain_offset - dnr_drop) + rng.normal(0.0, noise_std, size=FFT_BINS)

    # Occasional impulse ignition/static spikes unless Noise Blanker is active
    if not noise_blanker and rng.random() < 0.12:
        spectrum += rng.uniform(6.0, 14.0)

    # 1. Fixed HF Beacon / Carrier at 14.050 MHz
    spectrum += (52.0 + gain_offset) * np.exp(-((freqs_mhz - 14.050) ** 2) / (2 * 0.00045**2))

    # 2. Keyed CW Signal at 14.062 MHz (~18 WPM Morse envelope)
    cw_key = 1.0 if math.sin(t_now * 14.0) > 0.15 else 0.0
    if cw_key > 0.0:
        spectrum += (46.0 + gain_offset) * np.exp(-((freqs_mhz - 14.062) ** 2) / (2 * 0.00035**2))

    # 3. 20m FT8 Sub-band Activity (14.074 - 14.077 MHz, 15-second TX/RX slots)
    ft8_slot_phase = t_now % 15.0
    if ft8_slot_phase < 12.6:
        ft8_offsets = (0.0744, 0.0749, 0.0753, 0.0758, 0.0762, 0.0767)
        for idx, off in enumerate(ft8_offsets):
            f_tone = 14.000 + off + 0.00005 * math.sin(t_now * 3.0 + idx)
            amp = 36.0 + (idx % 3) * 6.0 + gain_offset
            spectrum += amp * np.exp(-((freqs_mhz - f_tone) ** 2) / (2 * 0.00018**2))

    # 4. Modulated USB Voice QSO at 14.195 MHz (2.4 kHz wide syllabic envelope)
    syllable = max(0.0, math.sin(t_now * 6.5) * math.cos(t_now * 2.3))
    if syllable > 0.05:
        ssb_mask = (freqs_mhz >= 14.1952) & (freqs_mhz <= 14.1976)
        spectrum[ssb_mask] += (38.0 * syllable + gain_offset) * rng.uniform(
            0.55, 1.0, size=int(np.sum(ssb_mask))
        )

    # 5. Simulated TX Sidetone / Self-Monitor when MOX / TX is keyed
    if tx_active:
        center_idx = FFT_BINS // 2
        spectrum[center_idx - 3 : center_idx + 4] = -42.0

    return np.clip(spectrum, -135.0, -30.0).astype(np.float32)


def main():
    parser = argparse.ArgumentParser(description="Hyperion SDR-100 Zynq-7000 UDP Simulator")
    parser.add_argument("--dest-ip", default="127.0.0.1", help="Desktop GUI host IP")
    parser.add_argument("--fps", type=float, default=30.0, help="Telemetry frame rate (Hz)")
    parser.add_argument("--span-khz", type=float, default=150.0, help="Panadapter span in kHz")
    args = parser.parse_args()

    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    rx_sock.bind(("0.0.0.0", ZYNQ_CONTROL_PORT))
    rx_sock.setblocking(False)

    cw_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    cw_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    cw_sock.bind(("0.0.0.0", ZYNQ_CW_PORT))
    cw_sock.setblocking(False)

    tx_aud_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx_aud_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tx_aud_sock.bind(("0.0.0.0", ZYNQ_TX_AUDIO_PORT))
    tx_aud_sock.setblocking(False)

    cw_state = {"wpm": 20, "sidetone_hz": 650, "key_down": False, "text_until": 0.0}
    audio_seq = 0
    audio_phase = 0.0
    next_audio_ts = time.time()

    tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    # Active Zynq DSP / VFO State (updated by PC control packets)
    rig = {
        "vfo_mhz": 14.074000,
        "mode": "USB",
        "filter_bw_hz": 2400,
        "rf_gain": 40.0,
        "af_gain": 65.0,
        "agc_mode": "FAST",
        "noise_blanker": False,
        "dnr_level": 1,
        "tx_active": False,
    }

    last_ctrl_ts = time.time()
    seq = 0
    frame_period = 1.0 / max(1.0, args.fps)
    span_hz = args.span_khz * 1000.0
    span_mhz = args.span_khz / 1000.0

    print(f"[ZYNQ-SIM] Streaming {FFT_BINS}-bin FFT @ {args.fps:.0f} FPS -> {args.dest_ip}:{ZYNQ_TELEMETRY_PORT}")
    print(f"[ZYNQ-SIM] Listening for PC CAT/DSP packets on UDP {ZYNQ_CONTROL_PORT} (Ctrl+C to stop)")

    try:
        while True:
            loop_start = time.time()

            # Drain all incoming control packets from desktop-gui
            while True:
                try:
                    pkt, _ = rx_sock.recvfrom(256)
                except BlockingIOError:
                    break
                parsed = unpack_control_packet(pkt)
                if parsed:
                    prev_vfo = rig["vfo_mhz"]
                    prev_mode = rig["mode"]
                    prev_tx = rig["tx_active"]
                    rig.update(parsed)
                    last_ctrl_ts = loop_start

                    if (
                        abs(rig["vfo_mhz"] - prev_vfo) > 1e-6
                        or rig["mode"] != prev_mode
                        or rig["tx_active"] != prev_tx
                    ):
                        print(
                            f"[ZYNQ-CMD] VFO={rig['vfo_mhz']:.6f} MHz | Mode={rig['mode']} "
                            f"| BW={rig['filter_bw_hz']} Hz | TX={'ON' if rig['tx_active'] else 'OFF'}"
                        )

            # Hardware TX Watchdog: unkey if PC heartbeat disappears for > 500 ms
            if rig["tx_active"] and (loop_start - last_ctrl_ts) > 0.50:
                rig["tx_active"] = False
                print("[ZYNQ-SAFE] TX Watchdog triggered (no PC heartbeat > 500 ms)")

            vfo_mhz = float(rig["vfo_mhz"])
            freqs_mhz = np.linspace(
                vfo_mhz - span_mhz / 2.0, vfo_mhz + span_mhz / 2.0, FFT_BINS, dtype=np.float32
            )
            spectrum = synthesize_hf_spectrum(
                freqs_mhz=freqs_mhz,
                t_now=loop_start,
                rf_gain=float(rig["rf_gain"]),
                noise_blanker=bool(rig["noise_blanker"]),
                dnr_level=int(rig["dnr_level"]),
                tx_active=bool(rig["tx_active"]),
            )

            # Compute in-passband S-meter reading around the VFO slice
            center_slice = spectrum[248:264]
            s_meter_dbm = float(np.max(center_slice))

            datagram = pack_telemetry_packet(
                seq=seq,
                vfo_hz=vfo_mhz * 1_000_000.0,
                span_hz=span_hz,
                s_meter_dbm=s_meter_dbm,
                mode=str(rig["mode"]),
                tx_active=bool(rig["tx_active"]),
                fft_bins=spectrum,
            )

            # Drain CW keyer packets (UDP 50005)
            while True:
                try:
                    cw_pkt, _ = cw_sock.recvfrom(256)
                except BlockingIOError:
                    break
                cw_cmd = unpack_cw_packet(cw_pkt)
                if cw_cmd:
                    cw_state["wpm"] = int(cw_cmd["wpm"])
                    cw_state["sidetone_hz"] = int(cw_cmd["sidetone_hz"])
                    cid = int(cw_cmd["cmd_id"])
                    if cid == CW_CMD_SEND_TEXT:
                        msg = str(cw_cmd["text"])
                        dit_sec = 1.2 / max(5, cw_state["wpm"])
                        cw_state["text_until"] = time.time() + (len(msg) * 9.0 * dit_sec)
                        print(f"[ZYNQ-CW] Keying '{msg}' @ {cw_state['wpm']} WPM ({cw_state['sidetone_hz']} Hz)")
                    elif cid == CW_CMD_ABORT:
                        cw_state["text_until"] = 0.0
                        cw_state["key_down"] = False
                        print("[ZYNQ-CW] Keying aborted")
                    elif cid == CW_CMD_KEY_DOWN:
                        cw_state["key_down"] = True
                    elif cid == CW_CMD_KEY_UP:
                        cw_state["key_down"] = False

            # Drain incoming PC TX audio packets (UDP 50004)
            while True:
                try:
                    tx_aud_sock.recvfrom(1024)
                except BlockingIOError:
                    break

            # Emit 10 ms (240-sample) 24 kHz PCM RX audio / CW sidetone frames (UDP 50003)
            now_aud = time.time()
            while next_audio_ts <= now_aud:
                t_vec = (np.arange(AUDIO_FRAME_SAMPLES, dtype=np.float32) / AUDIO_SAMPLE_RATE) + audio_phase
                audio_phase = float((audio_phase + (AUDIO_FRAME_SAMPLES / AUDIO_SAMPLE_RATE)) % 1.0)

                # Determine if CW sidetone is keying (manual hold or automated message dits/dahs)
                dit_rate = max(5, cw_state["wpm"]) / 1.2
                auto_cw_tone = (now_aud < cw_state["text_until"]) and (math.sin(now_aud * math.pi * dit_rate) > 0.0)
                if cw_state["key_down"] or auto_cw_tone:
                    tone = 9500.0 * np.sin(2.0 * math.pi * cw_state["sidetone_hz"] * t_vec)
                else:
                    # Subtle comfort noise + demodulated CW beat note around 14.062 MHz
                    tone = np.random.normal(0.0, 140.0, size=AUDIO_FRAME_SAMPLES)

                    # In CW mode, apply BFO pitch offset so tuning dead-on 14.062000 MHz
                    # produces a crisp beat note at cw_state["sidetone_hz"] (e.g., 650 Hz)
                    bfo_offset_mhz = (
                        (cw_state["sidetone_hz"] / 1_000_000.0)
                        if rig["mode"] == "CW"
                        else 0.0
                    )
                    effective_lo_mhz = vfo_mhz - bfo_offset_mhz
                    beat_hz = abs(effective_lo_mhz - 14.062000) * 1_000_000.0

                    # Gate the 14.062 MHz beacon with the same 18 WPM Morse envelope as the FFT
                    beacon_keyed = math.sin(now_aud * 14.0) > 0.15
                    if beacon_keyed and (150.0 <= beat_hz <= 2600.0):
                        tone += 4500.0 * np.sin(2.0 * math.pi * beat_hz * t_vec)

                pcm_frame = np.clip(tone, -32767.0, 32767.0).astype("<i2")
                with suppress(OSError):
                    tx_sock.sendto(pack_audio_packet(audio_seq, pcm_frame), (args.dest_ip, ZYNQ_RX_AUDIO_PORT))
                audio_seq += 1
                next_audio_ts += AUDIO_FRAME_SAMPLES / AUDIO_SAMPLE_RATE
            with suppress(OSError):
                tx_sock.sendto(datagram, (args.dest_ip, ZYNQ_TELEMETRY_PORT))

            seq += 1
            sleep_time = frame_period - (time.time() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    except KeyboardInterrupt:
        print("\n[ZYNQ-SIM] Stopped.")
    finally:
        rx_sock.close()
        tx_sock.close()


if __name__ == "__main__":
    main()