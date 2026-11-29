import math
import time
from dataclasses import dataclass, field

import numpy as np
from hardware.atu_serial import AtuSerialWorker
from imgui_bundle import imgui, immapp, implot  # type: ignore[import-not-found]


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
    show_atu_debug: bool = False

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
available_ports = atu_link.list_available_ports()
selected_port_idx = 0
_last_peak_vfo_mhz = state.vfo_mhz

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


def apply_hyperion_theme():
    """Configures a dark matte-charcoal cockpit theme with high-contrast cyan/emerald accents."""
    style = imgui.get_style()
    style.window_rounding = 6.0
    style.child_rounding = 6.0
    style.frame_rounding = 4.0
    style.grab_rounding = 4.0
    style.frame_border_size = 1.0
    style.child_border_size = 1.0
    style.item_spacing = imgui.ImVec2(7, 6)

    style.set_color_(imgui.Col_.window_bg, imgui.ImVec4(0.07, 0.08, 0.10, 1.0))
    style.set_color_(imgui.Col_.child_bg, imgui.ImVec4(0.10, 0.12, 0.15, 1.0))
    style.set_color_(imgui.Col_.border, imgui.ImVec4(0.20, 0.25, 0.32, 0.85))
    style.set_color_(imgui.Col_.frame_bg, imgui.ImVec4(0.14, 0.17, 0.22, 1.0))
    style.set_color_(imgui.Col_.frame_bg_hovered, imgui.ImVec4(0.19, 0.24, 0.31, 1.0))
    style.set_color_(imgui.Col_.frame_bg_active, imgui.ImVec4(0.22, 0.29, 0.38, 1.0))
    style.set_color_(imgui.Col_.button, imgui.ImVec4(0.16, 0.20, 0.27, 1.0))
    style.set_color_(imgui.Col_.button_hovered, imgui.ImVec4(0.21, 0.33, 0.45, 1.0))
    style.set_color_(imgui.Col_.button_active, imgui.ImVec4(0.14, 0.52, 0.78, 1.0))
    style.set_color_(imgui.Col_.header, imgui.ImVec4(0.16, 0.36, 0.52, 0.85))
    style.set_color_(imgui.Col_.header_hovered, imgui.ImVec4(0.20, 0.45, 0.65, 0.90))
    style.set_color_(imgui.Col_.separator, imgui.ImVec4(0.22, 0.28, 0.36, 0.80))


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


def update_telemetry():
    """Updates Zynq FFT placeholder, peak-hold trace, and simulated SWR fallback."""
    global _last_peak_vfo_mhz
    atu_link.on_vfo_changed(state.vfo_mhz)

    span_mhz = 0.150
    f_start = state.vfo_mhz - span_mhz / 2.0
    f_end = state.vfo_mhz + span_mhz / 2.0
    freqs = np.linspace(f_start, f_end, state.fft_bins, dtype=np.float32)

    # Simulated HF noise floor + fixed-frequency signals on 20m
    noise = -118.0 + np.random.normal(0, 2.2, size=state.fft_bins).astype(np.float32)
    sig_ft8 = 48.0 * np.exp(-((freqs - 14.074) ** 2) / (2 * 0.0012**2))
    sig_cw = 38.0 * np.exp(-((freqs - 14.045) ** 2) / (2 * 0.0004**2))
    sig_ssb = 42.0 * np.exp(-((freqs - 14.110) ** 2) / (2 * 0.0015**2))
    spectrum = (noise + sig_ft8 + sig_cw + sig_ssb).astype(np.float32)

    # Reset peak-hold trace if VFO moved significantly
    if abs(state.vfo_mhz - _last_peak_vfo_mhz) > 0.002:
        state.peak_hold_data = spectrum.copy()
        _last_peak_vfo_mhz = state.vfo_mhz
    else:
        state.peak_hold_data = np.maximum(spectrum, state.peak_hold_data - 0.18)

    state.waterfall_data = np.roll(state.waterfall_data, 1, axis=0)
    state.waterfall_data[0, :] = spectrum
    state.s_meter_dbm = float(np.max(spectrum[248:264]))

    # Enforce 3-minute Parsec safety TX timeout
    if state.tx_active and (time.time() - state.tx_start_time) >= state.tx_timeout_sec:
        state.tx_active = False

    # Simulate SWR/power only when physical ESP32-C3 serial link is offline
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


def draw_segmented_s_meter(dbm: float, width: float = 220.0, height: float = 22.0):
    """Draws a custom LED-segmented HF S-Meter (-127 dBm = S1, -73 dBm = S9, -33 dBm = +40)."""
    pos = imgui.get_cursor_screen_pos()
    draw_list = imgui.get_window_draw_list()
    imgui.dummy(imgui.ImVec2(width, height))

    p_max = imgui.ImVec2(pos.x + width, pos.y + height)
    draw_list.add_rect_filled(pos, p_max, imgui.get_color_u32(imgui.ImVec4(0.06, 0.07, 0.09, 1.0)), 4.0)
    draw_list.add_rect(pos, p_max, imgui.get_color_u32(imgui.ImVec4(0.24, 0.30, 0.38, 1.0)), 4.0)

    segments = 24
    norm = max(0.0, min(1.0, (dbm + 127.0) / 94.0))
    lit_count = round(norm * segments)

    pad = 3.0
    gap = 2.0
    seg_w = (width - 2 * pad - (segments - 1) * gap) / segments
    seg_h = height - 2 * pad

    for i in range(segments):
        x0 = pos.x + pad + i * (seg_w + gap)
        y0 = pos.y + pad
        x1 = x0 + seg_w
        y1 = y0 + seg_h

        if i < 14:
            on_col = imgui.ImVec4(0.18, 0.88, 0.55, 1.0)
            off_col = imgui.ImVec4(0.10, 0.22, 0.17, 0.65)
        elif i < 19:
            on_col = imgui.ImVec4(0.95, 0.72, 0.15, 1.0)
            off_col = imgui.ImVec4(0.25, 0.20, 0.10, 0.65)
        else:
            on_col = imgui.ImVec4(0.95, 0.24, 0.22, 1.0)
            off_col = imgui.ImVec4(0.26, 0.11, 0.11, 0.65)

        col = on_col if i < lit_count else off_col
        draw_list.add_rect_filled(imgui.ImVec2(x0, y0), imgui.ImVec2(x1, y1), imgui.get_color_u32(col), 1.5)


def draw_swr_gauge(swr: float, height: float = 20.0):
    """Draws a color-coded SWR bar gauge (green < 1.5, amber 1.5-2.5, red > 2.5)."""
    width = imgui.get_content_region_avail().x
    pos = imgui.get_cursor_screen_pos()
    draw_list = imgui.get_window_draw_list()
    imgui.dummy(imgui.ImVec2(width, height))

    p_max = imgui.ImVec2(pos.x + width, pos.y + height)
    draw_list.add_rect_filled(pos, p_max, imgui.get_color_u32(imgui.ImVec4(0.06, 0.07, 0.09, 1.0)), 4.0)
    draw_list.add_rect(pos, p_max, imgui.get_color_u32(imgui.ImVec4(0.24, 0.30, 0.38, 1.0)), 4.0)

    frac = min(1.0, max(0.0, (swr - 1.0) / 3.5))
    if swr <= 1.5:
        bar_col = imgui.ImVec4(0.18, 0.85, 0.50, 0.90)
    elif swr <= 2.5:
        bar_col = imgui.ImVec4(0.95, 0.70, 0.15, 0.90)
    else:
        bar_col = imgui.ImVec4(0.92, 0.22, 0.20, 0.95)

    if frac > 0.01:
        fill_max = imgui.ImVec2(pos.x + 2.0 + (width - 4.0) * frac, pos.y + height - 2.0)
        draw_list.add_rect_filled(
            imgui.ImVec2(pos.x + 2.0, pos.y + 2.0),
            fill_max,
            imgui.get_color_u32(bar_col),
            3.0,
        )

    label = f"SWR  {swr:.2f} : 1"
    text_sz = imgui.calc_text_size(label)
    text_pos = imgui.ImVec2(
        pos.x + (width - text_sz.x) * 0.5,
        pos.y + (height - text_sz.y) * 0.5,
    )
    draw_list.add_text(text_pos, imgui.get_color_u32(imgui.ImVec4(0.96, 0.98, 1.0, 1.0)), label)


def draw_relay_tile(label: str, sublabel: str, active: bool, width: float, accent_amber: bool = False) -> bool:
    """Draws a clickable hardware relay tile with a glowing status LED indicator."""
    pos = imgui.get_cursor_screen_pos()
    draw_list = imgui.get_window_draw_list()
    clicked = imgui.invisible_button(f"##tile_{label}", imgui.ImVec2(width, 44.0))
    hovered = imgui.is_item_hovered()

    if active:
        bg_col = imgui.ImVec4(0.24, 0.20, 0.11, 1.0) if accent_amber else imgui.ImVec4(0.11, 0.24, 0.20, 1.0)
        border_col = imgui.ImVec4(0.98, 0.74, 0.18, 0.95) if accent_amber else imgui.ImVec4(0.20, 0.95, 0.55, 0.95)
        led_col = imgui.ImVec4(1.0, 0.78, 0.20, 1.0) if accent_amber else imgui.ImVec4(0.22, 1.0, 0.55, 1.0)
        glow_col = imgui.ImVec4(1.0, 0.78, 0.20, 0.28) if accent_amber else imgui.ImVec4(0.22, 1.0, 0.55, 0.28)
    else:
        bg_col = imgui.ImVec4(0.16, 0.19, 0.24, 1.0) if hovered else imgui.ImVec4(0.13, 0.15, 0.19, 1.0)
        border_col = imgui.ImVec4(0.32, 0.38, 0.46, 1.0) if hovered else imgui.ImVec4(0.22, 0.26, 0.32, 1.0)
        led_col = imgui.ImVec4(0.24, 0.28, 0.34, 1.0)
        glow_col = None

    p_max = imgui.ImVec2(pos.x + width, pos.y + 44.0)
    draw_list.add_rect_filled(pos, p_max, imgui.get_color_u32(bg_col), 5.0)
    draw_list.add_rect(pos, p_max, imgui.get_color_u32(border_col), 5.0, thickness=1.5)

    led_center = imgui.ImVec2(pos.x + width - 8.5, pos.y + 9.5)
    if glow_col is not None:
        draw_list.add_circle_filled(led_center, 6.5, imgui.get_color_u32(glow_col))
    draw_list.add_circle_filled(led_center, 3.2, imgui.get_color_u32(led_col))

    draw_list.add_text(
        imgui.ImVec2(pos.x + 5.0, pos.y + 5.0),
        imgui.get_color_u32(imgui.ImVec4(0.95, 0.97, 1.0, 1.0)),
        label,
    )
    draw_list.add_text(
        imgui.ImVec2(pos.x + 4.0, pos.y + 24.0),
        imgui.get_color_u32(imgui.ImVec4(0.62, 0.70, 0.78, 1.0)),
        sublabel,
    )
    return clicked


def draw_machined_knob(
    label: str,
    value: float,
    v_min: float,
    v_max: float,
    drag_step: float,
    wheel_step: float,
    fmt: str,
    diameter: float,
    accent: imgui.ImVec4,
    endless_encoder: bool = False,
) -> tuple[bool, float]:
    """Draws a custom knurled-aluminum rotary dial with a glowing arc and finger dimple."""
    imgui.begin_group()
    draw_list = imgui.get_window_draw_list()

    # Center label above knob
    lbl_sz = imgui.calc_text_size(label)
    box_w = max(diameter + 14.0, lbl_sz.x + 6.0)
    start_pos = imgui.get_cursor_screen_pos()
    draw_list.add_text(
        imgui.ImVec2(start_pos.x + (box_w - lbl_sz.x) * 0.5, start_pos.y),
        imgui.get_color_u32(imgui.ImVec4(0.76, 0.83, 0.90, 1.0)),
        label,
    )
    imgui.set_cursor_screen_pos(imgui.ImVec2(start_pos.x + (box_w - diameter) * 0.5, start_pos.y + 18.0))

    knob_pos = imgui.get_cursor_screen_pos()
    imgui.invisible_button(f"##knob_{label}", imgui.ImVec2(diameter, diameter))
    hovered = imgui.is_item_hovered()
    active = imgui.is_item_active()

    changed = False
    new_val = value

    # Mouse vertical/horizontal drag
    if active:
        io = imgui.get_io()
        delta_px = -io.mouse_delta.y + io.mouse_delta.x * 0.5
        if abs(delta_px) > 0.0:
            new_val = max(v_min, min(v_max, new_val + delta_px * drag_step))
            changed = True

    # Mouse-wheel stepping
    if hovered:
        wheel = imgui.get_io().mouse_wheel
        if wheel != 0.0:
            new_val = max(v_min, min(v_max, new_val + wheel * wheel_step))
            changed = True

    radius = diameter * 0.5
    center = imgui.ImVec2(knob_pos.x + radius, knob_pos.y + radius)

    # 1. Outer bezel halo & 270-degree track arc
    arc_r = radius - 2.5
    a_start = math.radians(135.0)
    a_end = math.radians(405.0)

    if endless_encoder:
        # Full 360-degree subtle glowing ring for multi-turn VFO encoder
        ring_alpha = 0.75 if (hovered or active) else 0.40
        draw_list.add_circle(
            center,
            arc_r,
            imgui.get_color_u32(imgui.ImVec4(accent.x, accent.y, accent.z, ring_alpha)),
            48,
            2.2,
        )
        # Angle rotates smoothly with VFO frequency (1 revolution = 50 kHz)
        angle = ((new_val * 1000.0) % 50.0) / 50.0 * (2.0 * math.pi) - math.pi * 0.5
    else:
        # Bounded 270-degree potentiometer arc + tick marks
        draw_list.path_arc_to(center, arc_r, a_start, a_end, 32)
        draw_list.path_stroke(imgui.get_color_u32(imgui.ImVec4(0.18, 0.22, 0.28, 1.0)), thickness=2.5)

        frac = (new_val - v_min) / max(v_max - v_min, 1e-6)
        angle = a_start + frac * (a_end - a_start)
        if frac > 0.005:
            draw_list.path_arc_to(center, arc_r, a_start, angle, 32)
            draw_list.path_stroke(imgui.get_color_u32(accent), thickness=2.8)

    # 2. Machined Aluminum Body + Knurled Perimeter Ridges
    body_r = radius - 6.5
    knurl_count = 36 if endless_encoder else 28
    for k in range(knurl_count):
        ka = (2.0 * math.pi * k / knurl_count) + (angle if endless_encoder else 0.0)
        p0 = imgui.ImVec2(center.x + math.cos(ka) * (body_r - 1.5), center.y + math.sin(ka) * (body_r - 1.5))
        p1 = imgui.ImVec2(center.x + math.cos(ka) * (body_r + 1.4), center.y + math.sin(ka) * (body_r + 1.4))
        ridge_col = imgui.ImVec4(0.46, 0.52, 0.60, 0.90) if (k % 2 == 0) else imgui.ImVec4(0.16, 0.19, 0.24, 0.90)
        draw_list.add_line(p0, p1, imgui.get_color_u32(ridge_col), 1.4)

    # Metallic face layers (outer bevel -> brushed aluminum -> inner chamfer)
    draw_list.add_circle_filled(center, body_r, imgui.get_color_u32(imgui.ImVec4(0.24, 0.28, 0.34, 1.0)), 48)
    face_col = imgui.ImVec4(0.32, 0.37, 0.44, 1.0) if (hovered or active) else imgui.ImVec4(0.28, 0.32, 0.39, 1.0)
    draw_list.add_circle_filled(center, body_r - 2.2, imgui.get_color_u32(face_col), 48)
    draw_list.add_circle(center, body_r - 2.2, imgui.get_color_u32(imgui.ImVec4(0.55, 0.62, 0.70, 0.45)), 48, 1.0)

    # Subtle specular highlight arc on upper-left of aluminum cap
    draw_list.path_arc_to(center, body_r - 4.0, math.radians(200.0), math.radians(310.0), 20)
    draw_list.path_stroke(imgui.get_color_u32(imgui.ImVec4(0.85, 0.90, 0.96, 0.22)), thickness=1.5)

    # 3. Recessed Finger Dimple (VFO) or Glowing Pointer Pip (Gain)
    if endless_encoder:
        dimple_dist = body_r * 0.56
        dimple_r = max(5.0, body_r * 0.23)
        d_center = imgui.ImVec2(
            center.x + math.cos(angle) * dimple_dist,
            center.y + math.sin(angle) * dimple_dist,
        )
        # Machined concave recess shadow + rim highlight
        draw_list.add_circle_filled(d_center, dimple_r, imgui.get_color_u32(imgui.ImVec4(0.11, 0.13, 0.17, 1.0)), 24)
        draw_list.add_circle(d_center, dimple_r, imgui.get_color_u32(accent), 24, 1.3)
    else:
        p_in = imgui.ImVec2(center.x + math.cos(angle) * (body_r * 0.35), center.y + math.sin(angle) * (body_r * 0.35))
        p_out = imgui.ImVec2(center.x + math.cos(angle) * (body_r - 2.5), center.y + math.sin(angle) * (body_r - 2.5))
        draw_list.add_line(p_in, p_out, imgui.get_color_u32(accent), 2.6)

    # 4. Crisp Digital Value Readout Below Knob
    val_str = fmt % new_val
    val_sz = imgui.calc_text_size(val_str)
    draw_list.add_text(
        imgui.ImVec2(start_pos.x + (box_w - val_sz.x) * 0.5, knob_pos.y + diameter + 3.0),
        imgui.get_color_u32(accent),
        val_str,
    )

    # Reserve total bounding box so same_line() spaces adjacent knobs cleanly
    imgui.set_cursor_screen_pos(start_pos)
    imgui.dummy(imgui.ImVec2(box_w, diameter + 36.0))
    imgui.end_group()
    return changed, new_val


def draw_top_vfo_bar():
    imgui.begin_child("TopVFO", size=imgui.ImVec2(0, 114), child_flags=imgui.ChildFlags_.borders)

    # Branded Title + Large Digital VFO Frequency Readout
    imgui.begin_group()
    imgui.text_colored(imgui.ImVec4(0.35, 0.78, 0.98, 1.0), "HYPERION SDR-100  |  HF ALL-MODE TRANSCEIVER")
    imgui.push_font(None, 31.0)
    imgui.text_colored(imgui.ImVec4(0.20, 0.96, 0.54, 1.0), f"{state.vfo_mhz:09.6f} MHz")
    imgui.pop_font()
    imgui.end_group()

    imgui.same_line(spacing=24)

    # Segmented S-Meter Bar
    imgui.begin_group()
    s_num = max(1, min(9, round((state.s_meter_dbm + 127.0) / 6.0) + 1))
    over_db = max(0, round(state.s_meter_dbm + 73.0))
    s_label = f"S{s_num}+{over_db}dB" if over_db > 0 else f"S{s_num}"
    imgui.text(f"Signal: {s_label} ({state.s_meter_dbm:.1f} dBm)")
    draw_segmented_s_meter(state.s_meter_dbm, width=225.0, height=24.0)
    imgui.end_group()

    imgui.same_line(spacing=22)

    # Step Size & Filter Bandwidth Quick Selectors
    imgui.begin_group()
    imgui.text("Step:")
    imgui.same_line()
    for label, val_khz in STEP_OPTIONS:
        active = abs(state.step_khz - val_khz) < 1e-4
        if active:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.18, 0.58, 0.40, 1.0))
        if imgui.small_button(label):
            state.step_khz = val_khz
        if active:
            imgui.pop_style_color()
        imgui.same_line()

    imgui.new_line()
    imgui.text("Filter:")
    imgui.same_line()
    for label, bw_hz in BW_OPTIONS:
        active = state.filter_bw_hz == bw_hz
        if active:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.55, 0.85, 1.0))
        if imgui.small_button(label):
            state.filter_bw_hz = bw_hz
        if active:
            imgui.pop_style_color()
        imgui.same_line()
    imgui.end_group()

    imgui.same_line(spacing=22)

    # TX / PTT Toggle with Safety Watchdog Countdown
    if state.tx_active:
        remaining = max(0.0, state.tx_timeout_sec - (time.time() - state.tx_start_time))
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.85, 0.15, 0.15, 1.0))
        if imgui.button(f"TX ACTIVE ({remaining:.0f}s)", size=imgui.ImVec2(160, 48)):
            state.tx_active = False
        imgui.pop_style_color()
    else:
        if imgui.button("MOX / TX", size=imgui.ImVec2(160, 48)):
            state.tx_active = True
            state.tx_start_time = time.time()

    # Band & Mode Quick-Select Row
    for band_name, freq in HF_BANDS:
        in_band = abs(state.vfo_mhz - freq) < 0.35
        if in_band:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.16, 0.42, 0.58, 1.0))
        if imgui.button(band_name, size=imgui.ImVec2(48, 25)):
            state.vfo_mhz = freq
            atu_link.on_vfo_changed(state.vfo_mhz)
        if in_band:
            imgui.pop_style_color()
        imgui.same_line()

    imgui.dummy(imgui.ImVec2(14, 0))
    imgui.same_line()

    for m in MODES:
        is_selected = state.mode == m
        if is_selected:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.55, 0.85, 1.0))
        if imgui.button(m, size=imgui.ImVec2(45, 25)):
            state.mode = m
            state.filter_bw_hz = MODE_DEFAULT_BW.get(m, 2400)
        if is_selected:
            imgui.pop_style_color()
        imgui.same_line()

    imgui.end_child()


def _draw_passband_overlay(y_min: float, y_max: float):
    """Draws the shaded demodulation filter passband and VFO carrier line inside an active ImPlot."""
    f_low, f_high = get_filter_edges_mhz()
    draw_list = implot.get_plot_draw_list()

    p_top_left = implot.plot_to_pixels(implot.Point(f_low, y_max))
    p_bot_right = implot.plot_to_pixels(implot.Point(f_high, y_min))
    p_vfo_top = implot.plot_to_pixels(implot.Point(state.vfo_mhz, y_max))
    p_vfo_bot = implot.plot_to_pixels(implot.Point(state.vfo_mhz, y_min))

    fill_col = imgui.get_color_u32(imgui.ImVec4(0.15, 0.75, 0.95, 0.22))
    border_col = imgui.get_color_u32(imgui.ImVec4(0.25, 0.85, 1.0, 0.65))
    vfo_col = imgui.get_color_u32(imgui.ImVec4(0.2, 1.0, 0.45, 0.95))

    implot.push_plot_clip_rect()
    draw_list.add_rect_filled(p_top_left, p_bot_right, fill_col)
    draw_list.add_rect(p_top_left, p_bot_right, border_col, rounding=0.0, thickness=1.5)
    draw_list.add_line(p_vfo_top, p_vfo_bot, vfo_col, 2.0)
    implot.pop_plot_clip_rect()


def _handle_plot_mouse_tuning():
    """Handles left-click-to-tune and mouse-wheel VFO stepping when hovering a plot."""
    if not implot.is_plot_hovered():
        return

    if imgui.is_mouse_clicked(imgui.MouseButton_.left):
        mouse_pt = implot.get_plot_mouse_pos()
        set_vfo_snapped(mouse_pt.x)

    wheel = imgui.get_io().mouse_wheel
    if wheel != 0.0:
        delta_mhz = (wheel * state.step_khz) / 1000.0
        set_vfo_snapped(state.vfo_mhz + delta_mhz)


def draw_panadapter(freqs: np.ndarray, spectrum: np.ndarray):
    imgui.begin_child("PanadapterPane", size=imgui.ImVec2(-395, 0), child_flags=imgui.ChildFlags_.borders)

    avail_h = imgui.get_content_region_avail().y
    spec_h = avail_h * 0.46
    wf_h = avail_h * 0.52

    plot_flags = implot.Flags_.no_menus | implot.Flags_.no_box_select
    axis_flags = implot.AxisFlags_.no_menus

    if implot.begin_plot("##Spectrum", size=imgui.ImVec2(-1, spec_h), flags=plot_flags):
        implot.setup_axes("Frequency (MHz)", "dBm", x_flags=axis_flags, y_flags=axis_flags)
        implot.setup_axis_limits(
            implot.ImAxis_.x1, float(freqs[0]), float(freqs[-1]), imgui.Cond_.always
        )
        implot.setup_axis_limits(implot.ImAxis_.y1, -135.0, -35.0, imgui.Cond_.always)

        # Shaded gradient under live spectrum curve
        implot.plot_shaded("##SpecFill", freqs, spectrum, -135.0, spec=implot.Spec(fill_alpha=0.24))

        if state.peak_hold_enabled:
            implot.plot_line("Peak Hold", freqs, state.peak_hold_data)

        implot.plot_line("RX Spectrum", freqs, spectrum)
        _draw_passband_overlay(-135.0, -35.0)
        _handle_plot_mouse_tuning()
        implot.end_plot()

    implot.push_colormap(implot.Colormap_.plasma)
    if implot.begin_plot("##Waterfall", size=imgui.ImVec2(-1, wf_h), flags=plot_flags):
        implot.setup_axes("Frequency (MHz)", "History", x_flags=axis_flags, y_flags=axis_flags)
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
        _draw_passband_overlay(0.0, 1.0)
        _handle_plot_mouse_tuning()
        implot.end_plot()
    implot.pop_colormap()

    imgui.end_child()


def draw_right_control_rack():
    global available_ports, selected_port_idx
    imgui.begin_child("RightRack", size=imgui.ImVec2(0, 0), child_flags=imgui.ChildFlags_.borders)

    # 1. Machined Knurled-Aluminum VFO & Gain Dials
    imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "TUNING & GAIN")
    imgui.separator()

    vfo_step_mhz = state.step_khz / 1000.0
    vfo_changed, state.vfo_mhz = draw_machined_knob(
        "MAIN VFO",
        state.vfo_mhz,
        1.800,
        30.000,
        drag_step=vfo_step_mhz * 0.25,
        wheel_step=vfo_step_mhz,
        fmt="%.4f",
        diameter=82.0,
        accent=imgui.ImVec4(0.20, 0.94, 0.54, 1.0),
        endless_encoder=True,
    )
    if vfo_changed:
        set_vfo_snapped(state.vfo_mhz)

    imgui.same_line(spacing=22)
    _, state.rf_gain = draw_machined_knob(
        "RF GAIN",
        state.rf_gain,
        0.0,
        60.0,
        drag_step=0.25,
        wheel_step=2.0,
        fmt="%.0f dB",
        diameter=64.0,
        accent=imgui.ImVec4(0.25, 0.80, 1.0, 1.0),
        endless_encoder=False,
    )

    imgui.same_line(spacing=22)
    _, state.af_gain = draw_machined_knob(
        "AF GAIN",
        state.af_gain,
        0.0,
        100.0,
        drag_step=0.40,
        wheel_step=3.0,
        fmt="%.0f%%",
        diameter=64.0,
        accent=imgui.ImVec4(0.98, 0.72, 0.18, 1.0),
        endless_encoder=False,
    )

    imgui.spacing()
    imgui.separator()
    imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "7x7 ATU CONTROLLER (ESP32-C3)")
    imgui.same_line(imgui.get_content_region_avail().x - 78.0)
    was_debug = state.show_atu_debug
    if was_debug:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.45, 0.12, 1.0))
    if imgui.small_button("Debug: ON" if was_debug else "Debug: OFF"):
        state.show_atu_debug = not was_debug
    if was_debug:
        imgui.pop_style_color()
    imgui.separator()

    # 2. Serial Connection Controls
    imgui.set_next_item_width(120)
    if available_ports:
        selected_port_idx = min(selected_port_idx, len(available_ports) - 1)
        _, selected_port_idx = imgui.combo(
            "##ComPort", selected_port_idx, available_ports
        )
    else:
        imgui.combo("##ComPort", 0, ["No Ports"])

    imgui.same_line()
    if imgui.button("Refresh", size=imgui.ImVec2(68, 0)):
        available_ports = atu_link.list_available_ports()

    imgui.same_line()
    if atu_link.connected:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.2, 0.2, 1.0))
        if imgui.button("Disconnect", size=imgui.ImVec2(98, 0)):
            atu_link.disconnect()
        imgui.pop_style_color()
    else:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.6, 0.3, 1.0))
        if imgui.button("Connect", size=imgui.ImVec2(98, 0)) and available_ports:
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

    # 3. Forward / Reflected Power & Color-Coded SWR Gauge
    imgui.text(f"FWD: {state.fwd_power_w:5.1f} W   |   REF: {state.ref_power_w:4.1f} W")
    draw_swr_gauge(state.swr, height=22.0)

    # 4. Tune & Bypass Action Buttons
    half_w = (imgui.get_content_region_avail().x - 8.0) * 0.5
    if state.atu_tuning:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.85, 0.55, 0.1, 1.0))
        imgui.button("TUNING...", size=imgui.ImVec2(half_w, 34))
        imgui.pop_style_color()
    else:
        if imgui.button("AUTO TUNE", size=imgui.ImVec2(half_w, 34)):
            if atu_link.connected:
                atu_link.trigger_tune()
            else:
                state.atu_tuning = True

    imgui.same_line()
    bypassed = not bool(state.u5_c_mask & (1 << 7))
    if not bypassed:
        imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.16, 0.52, 0.36, 1.0))
    if imgui.button("ATU: ACTIVE" if not bypassed else "ATU: BYPASSED", size=imgui.ImVec2(half_w, 34)):
        if bypassed:
            state.u5_c_mask |= 1 << 7
            atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)
        else:
            state.u4_l_mask = 0x00
            state.u5_c_mask = 0x00
            atu_link.set_bypass()
    if not bypassed:
        imgui.pop_style_color()

    # 5. Collapsible Debug Section: K16 Topology & 14 LED Relay Tiles (U4 & U5)
    if state.show_atu_debug:
        imgui.spacing()

        # K16 L/C Reversal Toggle (U4 Bit 7)
        c_on_tx = bool(state.u4_l_mask & (1 << 7))
        if imgui.button(
            f"K16 Topology: {'C on TX (<50R)' if c_on_tx else 'C on ANT (>50R)'}",
            size=imgui.ImVec2(-1, 28),
        ):
            state.u4_l_mask ^= 1 << 7
            atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)

        imgui.spacing()

        # Glowing 7-Column LED Relay Banks (U4 Inductors & U5 Capacitors)
        avail_w = imgui.get_content_region_avail().x
        tile_w = (avail_w - 6 * 5.0) / 7.0

        imgui.text(f"U4 Series Inductors (0x{state.u4_l_mask:02X}):")
        for i, label in enumerate(L_VALUES):
            active = bool(state.u4_l_mask & (1 << i))
            if draw_relay_tile(f"L{i+1}", label, active, width=tile_w, accent_amber=True):
                state.u4_l_mask ^= 1 << i
                atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)
            if i < 6:
                imgui.same_line(spacing=5.0)

        imgui.spacing()
        imgui.text(f"U5 Shunt Capacitors (0x{state.u5_c_mask:02X}):")
        for i, label in enumerate(C_VALUES):
            active = bool(state.u5_c_mask & (1 << i))
            if draw_relay_tile(f"C{i+1}", label, active, width=tile_w, accent_amber=False):
                state.u5_c_mask ^= 1 << i
                atu_link.send_relays(state.u4_l_mask, state.u5_c_mask)
            if i < 6:
                imgui.same_line(spacing=5.0)

    imgui.spacing()
    imgui.separator()
    imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "RECEIVER DSP & DISPLAY")
    imgui.separator()

    # 6. Receiver DSP Controls (AGC, Noise Blanker, DNR, Peak Hold)
    imgui.text("AGC:")
    imgui.same_line()
    for agc in AGC_MODES:
        selected = state.agc_mode == agc
        if selected:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.55, 0.85, 1.0))
        if imgui.small_button(agc):
            state.agc_mode = agc
        if selected:
            imgui.pop_style_color()
        imgui.same_line()

    imgui.new_line()
    _, state.noise_blanker = imgui.checkbox("Noise Blanker (NB)", state.noise_blanker)
    imgui.same_line(spacing=20)
    _, state.peak_hold_enabled = imgui.checkbox("Peak Hold", state.peak_hold_enabled)

    imgui.set_next_item_width(-1)
    _, state.dnr_level = imgui.slider_int("##DNR", state.dnr_level, 0, 5, format="DNR Level: %d")

    imgui.end_child()


_theme_applied = False


def gui():
    global _theme_applied
    if not _theme_applied:
        apply_hyperion_theme()
        _theme_applied = True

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
            window_size=(1500, 900),
            fps_idle=60.0,
        )
    finally:
        atu_link.disconnect()