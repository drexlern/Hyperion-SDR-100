import time
from dataclasses import dataclass, field

import numpy as np
from hardware.atu_serial import AtuSerialWorker
from imgui_bundle import imgui, imgui_knobs, immapp, implot  # type: ignore[import-not-found]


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

    # Waterfall History Buffer (120 rows x 512 frequency bins)
    fft_bins: int = 512
    waterfall_rows: int = 120
    waterfall_data: np.ndarray = field(
        default_factory=lambda: np.full((120, 512), -120.0, dtype=np.float32)
    )


state = RadioState()
atu_link = AtuSerialWorker(state)
available_ports = atu_link.list_available_ports()
selected_port_idx = 0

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

L_VALUES = ["0.05uH", "0.10uH", "0.22uH", "0.45uH", "1.0uH", "2.2uH", "4.5uH"]
C_VALUES = ["10pF", "22pF", "47pF", "100pF", "220pF", "470pF", "1000pF"]


def update_telemetry():
    """Updates Zynq FFT placeholder and falls back to simulated SWR if ESP32 is offline."""
    span_mhz = 0.150
    f_start = state.vfo_mhz - span_mhz / 2.0
    f_end = state.vfo_mhz + span_mhz / 2.0
    freqs = np.linspace(f_start, f_end, state.fft_bins, dtype=np.float32)

    atu_link.on_vfo_changed(state.vfo_mhz)

    noise = -118.0 + np.random.normal(0, 2.2, size=state.fft_bins).astype(np.float32)
    sig_center = 48.0 * np.exp(-((freqs - state.vfo_mhz) ** 2) / (2 * 0.0012**2))
    sig_offset = 35.0 * np.exp(
        -((freqs - (state.vfo_mhz + 0.028)) ** 2) / (2 * 0.0008**2)
    )
    spectrum = (noise + sig_center + sig_offset).astype(np.float32)

    state.waterfall_data = np.roll(state.waterfall_data, 1, axis=0)
    state.waterfall_data[0, :] = spectrum
    state.s_meter_dbm = float(np.max(spectrum[248:264]))

    # Enforce 3-minute Parsec safety TX timeout
    if state.tx_active and (time.time() - state.tx_start_time) >= state.tx_timeout_sec:
            state.tx_active = False

    # Only simulate SWR/power if physical ESP32-C3 serial link is disconnected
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


def draw_top_vfo_bar():
    imgui.begin_child("TopVFO", size=imgui.ImVec2(0, 105), child_flags=imgui.ChildFlags_.borders)
# Large Digital VFO Frequency Display
    imgui.push_font(None, 32.0)
    imgui.text_colored(imgui.ImVec4(0.2, 0.95, 0.5, 1.0), f"{state.vfo_mhz:09.6f} MHz")
    imgui.pop_font()

    imgui.same_line(spacing=30)

    s_units = max(0.0, min(1.0, (state.s_meter_dbm + 127.0) / 80.0))
    imgui.begin_group()
    imgui.text(f"S-Meter: {state.s_meter_dbm:.1f} dBm")
    imgui.progress_bar(s_units, size_arg=imgui.ImVec2(220, 22), overlay="")
    imgui.end_group()

    imgui.same_line(spacing=30)

    if state.tx_active:
        remaining = max(0.0, state.tx_timeout_sec - (time.time() - state.tx_start_time))
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.85, 0.15, 0.15, 1.0))
        if imgui.button(f"TX ACTIVE ({remaining:.0f}s)", size=imgui.ImVec2(160, 45)):
            state.tx_active = False
        imgui.pop_style_color()
    else:
        if imgui.button("MOX / TX", size=imgui.ImVec2(160, 45)):
            state.tx_active = True
            state.tx_start_time = time.time()

    for band_name, freq in HF_BANDS:
        if imgui.button(band_name, size=imgui.ImVec2(48, 26)):
            state.vfo_mhz = freq
        imgui.same_line()

    imgui.dummy(imgui.ImVec2(15, 0))
    imgui.same_line()

    for m in MODES:
        is_selected = state.mode == m
        if is_selected:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.55, 0.85, 1.0))
        if imgui.button(m, size=imgui.ImVec2(45, 26)):
            state.mode = m
        if is_selected:
            imgui.pop_style_color()
        imgui.same_line()

    imgui.end_child()


def draw_panadapter(freqs: np.ndarray, spectrum: np.ndarray):
    imgui.begin_child("PanadapterPane", size=imgui.ImVec2(-380, 0), child_flags=imgui.ChildFlags_.borders)

    avail_h = imgui.get_content_region_avail().y
    spec_h = avail_h * 0.45
    wf_h = avail_h * 0.53

    if implot.begin_plot("##Spectrum", size=imgui.ImVec2(-1, spec_h)):
        implot.setup_axes("Frequency (MHz)", "dBm")
        implot.setup_axis_limits(
            implot.ImAxis_.x1, float(freqs[0]), float(freqs[-1]), imgui.Cond_.always
        )
        implot.setup_axis_limits(implot.ImAxis_.y1, -135.0, -35.0, imgui.Cond_.always)
        implot.plot_line("RX Spectrum", freqs, spectrum)
        implot.end_plot()

    implot.push_colormap(implot.Colormap_.viridis)
    if implot.begin_plot("##Waterfall", size=imgui.ImVec2(-1, wf_h)):
        implot.setup_axes("Frequency (MHz)", "History")
        implot.setup_axis_limits(
            implot.ImAxis_.x1, float(freqs[0]), float(freqs[-1]), imgui.Cond_.always
        )
        implot.setup_axis_limits(implot.ImAxis_.y1, 0.0, 1.0, imgui.Cond_.always)
        implot.plot_heatmap(
            "##WFHeat",
            state.waterfall_data,
            scale_min=-125.0,
            scale_max=-55.0,
            label_fmt="",
            bounds_min=implot.Point(float(freqs[0]), 0.0),
            bounds_max=implot.Point(float(freqs[-1]), 1.0),
        )
        implot.end_plot()
    implot.pop_colormap()

    imgui.end_child()


def draw_right_control_rack():
    global available_ports, selected_port_idx
    imgui.begin_child("RightRack", size=imgui.ImVec2(0, 0), child_flags=imgui.ChildFlags_.borders)

    # VFO & Gain Knobs
    imgui.text("TUNING & GAIN")
    imgui.separator()
    _, state.vfo_mhz = imgui_knobs.knob(
        "VFO", state.vfo_mhz, 1.800, 30.000, speed=0.001, format="%.4f", size=65
    )
    imgui.same_line()
    _, state.rf_gain = imgui_knobs.knob(
        "RF Gain", state.rf_gain, 0.0, 60.0, format="%.0f dB", size=65
    )
    imgui.same_line()
    _, state.af_gain = imgui_knobs.knob(
        "AF Gain", state.af_gain, 0.0, 100.0, format="%.0f%%", size=65
    )

    imgui.spacing()
    imgui.separator()
    imgui.text("7x7 ATU CONTROLLER (ESP32-C3)")
    imgui.separator()

    # Serial Connection Controls
    imgui.set_next_item_width(115)
    if available_ports:
        selected_port_idx = min(selected_port_idx, len(available_ports) - 1)
        _, selected_port_idx = imgui.combo(
            "##ComPort", selected_port_idx, available_ports
        )
    else:
        imgui.combo("##ComPort", 0, ["No Ports"])

    imgui.same_line()
    if imgui.button("Refresh", size=imgui.ImVec2(65, 0)):
        available_ports = atu_link.list_available_ports()

    imgui.same_line()
    if atu_link.connected:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.2, 0.2, 1.0))
        if imgui.button("Disconnect", size=imgui.ImVec2(95, 0)):
            atu_link.disconnect()
        imgui.pop_style_color()
    else:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.6, 0.3, 1.0))
        if imgui.button("Connect", size=imgui.ImVec2(95, 0)) and available_ports:
            atu_link.connect(available_ports[selected_port_idx])
        imgui.pop_style_color()

    status_color = (
        imgui.ImVec4(0.2, 0.9, 0.4, 1.0)
        if atu_link.connected
        else imgui.ImVec4(0.7, 0.7, 0.7, 1.0)
    )
    imgui.text_colored(status_color, atu_link.status_msg)

    imgui.text_colored(imgui.ImVec4(0.45, 0.8, 1.0, 1.0), f"Memory: {atu_link.memory_badge}")
    imgui.same_line()
    if imgui.small_button("Clear Mem"):
      atu_link.clear_all_memories()

    if atu_link.last_error:
        imgui.text_colored(imgui.ImVec4(1.0, 0.35, 0.25, 1.0), atu_link.last_error)

    imgui.spacing()

    # Forward / Reflected Power & SWR Telemetry
    imgui.text(f"FWD: {state.fwd_power_w:5.1f} W   |   REF: {state.ref_power_w:4.1f} W")
    swr_norm = min(1.0, max(0.0, (state.swr - 1.0) / 4.0))
    imgui.progress_bar(swr_norm, size_arg=imgui.ImVec2(-1, 20), overlay=f"SWR {state.swr:.2f} : 1")

    # Tune & Bypass Action Buttons
    if state.atu_tuning:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.85, 0.55, 0.1, 1.0))
        imgui.button("TUNING...", size=imgui.ImVec2(165, 34))
        imgui.pop_style_color()
    else:
        if imgui.button("AUTO TUNE", size=imgui.ImVec2(165, 34)):
            if atu_link.connected:
                atu_link.trigger_tune()
            else:
                state.atu_tuning = True

    imgui.same_line()
    bypassed = not bool(state.u5_c_mask & (1 << 7))
    if imgui.button("BYPASS" if not bypassed else "ACTIVE", size=imgui.ImVec2(165, 34)):
        if bypassed:
            state.u5_c_mask |= 1 << 7
            atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)
        else:
            state.u4_l_mask = 0x00
            state.u5_c_mask = 0x00
            atu_link.set_bypass()

    # K16 L/C Reversal Toggle (U4 Bit 7)
    c_on_tx = bool(state.u4_l_mask & (1 << 7))
    if imgui.button(
        f"L/C Topology: {'C on TX (<50R)' if c_on_tx else 'C on ANT (>50R)'}",
        size=imgui.ImVec2(-1, 28),
    ):
        state.u4_l_mask ^= 1 << 7
        atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)

    imgui.spacing()
    imgui.text(f"U4 Series Inductors (0x{state.u4_l_mask:02X}):")
    for i, label in enumerate(L_VALUES):
        active = bool(state.u4_l_mask & (1 << i))
        changed, new_val = imgui.checkbox(f"L{i+1} ({label})", active)
        if changed:
            if new_val:
                state.u4_l_mask |= 1 << i
            else:
                state.u4_l_mask &= ~(1 << i)
            atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)

    imgui.spacing()
    imgui.text(f"U5 Shunt Capacitors (0x{state.u5_c_mask:02X}):")
    for i, label in enumerate(C_VALUES):
        active = bool(state.u5_c_mask & (1 << i))
        changed, new_val = imgui.checkbox(f"C{i+1} ({label})", active)
        if changed:
            if new_val:
                state.u5_c_mask |= 1 << i
            else:
                state.u5_c_mask &= ~(1 << i)
            atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)

    imgui.end_child()


def gui():
    freqs, spectrum = update_telemetry()
    draw_top_vfo_bar()
    draw_panadapter(freqs, spectrum)
    imgui.same_line()
    draw_right_control_rack()


if __name__ == "__main__":
    try:
        immapp.run(
            gui,
            with_implot=True,
            window_title="Hyperion SDR-100 — Control Head & 7x7 ATU",
            window_size=(1480, 880),
        )
    finally:
        atu_link.disconnect()