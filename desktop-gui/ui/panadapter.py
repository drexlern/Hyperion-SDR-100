import numpy as np
from imgui_bundle import imgui, implot  # type: ignore[import-not-found]
from state import get_filter_edges_mhz, set_vfo_snapped, state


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
    """Renders the dockable/floating real-time FFT spectrum panadapter and 2D waterfall."""
    if not state.win_panadapter:
        return

    expanded, state.win_panadapter = imgui.begin("Panadapter & Waterfall", state.win_panadapter)
    if expanded:
        avail_h = imgui.get_content_region_avail().y
        spec_h = max(120.0, avail_h * 0.46)
        wf_h = max(120.0, avail_h * 0.51)

        plot_flags = implot.Flags_.no_menus | implot.Flags_.no_box_select
        axis_flags = implot.AxisFlags_.no_menus

        if implot.begin_plot("##Spectrum", size=imgui.ImVec2(-1, spec_h), flags=plot_flags):
            implot.setup_axes("Frequency (MHz)", "dBm", x_flags=axis_flags, y_flags=axis_flags)
            implot.setup_axis_limits(
                implot.ImAxis_.x1, float(freqs[0]), float(freqs[-1]), imgui.Cond_.always
            )
            implot.setup_axis_limits(implot.ImAxis_.y1, -135.0, -35.0, imgui.Cond_.always)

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

    imgui.end()