import time

from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import (
    BW_OPTIONS,
    HF_BANDS,
    MODE_DEFAULT_BW,
    MODES,
    STEP_OPTIONS,
    atu_link,
    set_vfo_snapped,
    state,
)
from ui.widgets import draw_machined_knob, draw_segmented_s_meter, draw_swr_gauge


def draw_top_vfo_bar():
    """Renders the dockable/floating VFO frequency readout, S-meter, band/mode, and TX bar."""
    if not state.win_vfo_bar:
        return

    expanded, state.win_vfo_bar = imgui.begin("VFO, Band & Mode", state.win_vfo_bar)
    if expanded:
        # Branded Title + Large Digital VFO Frequency Readout
        imgui.begin_group()
        imgui.text_colored(imgui.ImVec4(0.35, 0.78, 0.98, 1.0), "HYPERION SDR-100  |  HF TRANSCEIVER")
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

    imgui.end()


def draw_tuning_and_atu_actions():
    """Renders the dockable/floating Tuning & Gain dials, SWR gauge, and ATU Tune/Bypass window."""
    if not state.win_tuning_atu:
        return

    expanded, state.win_tuning_atu = imgui.begin("Tuning, Gain & ATU", state.win_tuning_atu)
    if expanded:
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
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "ATU MATCHING & SWR")
        imgui.separator()

        imgui.text(f"FWD: {state.fwd_power_w:5.1f} W   |   REF: {state.ref_power_w:4.1f} W")
        draw_swr_gauge(state.swr, height=22.0)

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

    imgui.end()