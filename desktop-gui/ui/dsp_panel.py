from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import AGC_MODES, state


def draw_dsp_panel():
    """Renders the dockable/floating receiver DSP & display controls window."""
    if not state.win_dsp:
        return

    expanded, state.win_dsp = imgui.begin("Receiver DSP & Display", state.win_dsp)
    if expanded:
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

    imgui.end()