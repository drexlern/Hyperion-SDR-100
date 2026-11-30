from imgui_bundle import hello_imgui, imgui, immapp  # type: ignore[import-not-found]
from state import (
    atu_link,
    cat_server,
    rigctld_server,
    state,
    update_telemetry,
    zynq_audio,
    zynq_link,
)
from ui.atu_debug import draw_atu_debug_panel
from ui.cat_panel import draw_cat_bridge_panel
from ui.cw_panel import draw_cw_panel
from ui.dsp_panel import draw_dsp_panel
from ui.panadapter import draw_panadapter
from ui.vfo_controls import draw_top_vfo_bar, draw_tuning_and_atu_actions
from ui.widgets import apply_hyperion_theme
from ui.zynq_panel import draw_zynq_panel

_theme_applied = False


def draw_menu_bar():
    """Top menu bar allowing panels to be shown/hidden or popped out to other monitors."""
    if imgui.begin_menu("Panels"):
        _, state.win_vfo_bar = imgui.menu_item("VFO, Band & Mode", "", state.win_vfo_bar)
        _, state.win_panadapter = imgui.menu_item("Panadapter & Waterfall", "", state.win_panadapter)
        _, state.win_tuning_atu = imgui.menu_item("Tuning, Gain & ATU", "", state.win_tuning_atu)
        _, state.win_dsp = imgui.menu_item("Receiver DSP & Display", "", state.win_dsp)
        _, state.win_zynq = imgui.menu_item("Zynq-7000 Link & Audio", "", state.win_zynq)
        _, state.win_cw = imgui.menu_item("CW Keyer", "", state.win_cw)
        _, state.win_cat_bridge = imgui.menu_item("CAT & Nexus Bridge", "", state.win_cat_bridge)
        imgui.separator()
        _, state.win_atu_debug = imgui.menu_item("ATU Hardware Debug (ESP32-C3)", "", state.win_atu_debug)
        imgui.end_menu()

    if imgui.begin_menu("Layout"):
        if imgui.menu_item("Show All Operating Panels", "", False):
            state.win_vfo_bar = True
            state.win_panadapter = True
            state.win_tuning_atu = True
            state.win_dsp = True
            state.win_zynq = True
            state.win_cw = True
            state.win_cat_bridge = True
        if imgui.menu_item("Bench Debug Mode (Open ATU Matrix)", "", False):
            state.win_atu_debug = True
        imgui.end_menu()


def gui():
    global _theme_applied
    if not _theme_applied:
        apply_hyperion_theme()
        _theme_applied = True

    freqs, spectrum = update_telemetry()

    draw_top_vfo_bar()
    draw_panadapter(freqs, spectrum)
    draw_tuning_and_atu_actions()
    draw_atu_debug_panel()
    draw_dsp_panel()
    draw_zynq_panel()
    draw_cw_panel()
    draw_cat_bridge_panel()


def create_default_docking_splits() -> list[hello_imgui.DockingSplit]:
    split_top = hello_imgui.DockingSplit()
    split_top.initial_dock = "MainDockSpace"
    split_top.new_dock = "TopDock"
    split_top.direction = imgui.Dir.up
    split_top.ratio = 0.16

    split_right = hello_imgui.DockingSplit()
    split_right.initial_dock = "MainDockSpace"
    split_right.new_dock = "RightDock"
    split_right.direction = imgui.Dir.right
    split_right.ratio = 0.28

    split_right_bot = hello_imgui.DockingSplit()
    split_right_bot.initial_dock = "RightDock"
    split_right_bot.new_dock = "RightBottomDock"
    split_right_bot.direction = imgui.Dir.down
    split_right_bot.ratio = 0.48

    return [split_top, split_right, split_right_bot]


def create_dockable_windows() -> list[hello_imgui.DockableWindow]:
    w_vfo = hello_imgui.DockableWindow()
    w_vfo.label = "VFO, Band & Mode"
    w_vfo.dock_space_name = "TopDock"
    w_vfo.include_in_view_menu = False

    w_pan = hello_imgui.DockableWindow()
    w_pan.label = "Panadapter & Waterfall"
    w_pan.dock_space_name = "MainDockSpace"
    w_pan.include_in_view_menu = False

    w_tune = hello_imgui.DockableWindow()
    w_tune.label = "Tuning, Gain & ATU"
    w_tune.dock_space_name = "RightDock"
    w_tune.include_in_view_menu = False

    w_dsp = hello_imgui.DockableWindow()
    w_dsp.label = "Receiver DSP & Display"
    w_dsp.dock_space_name = "RightBottomDock"
    w_dsp.include_in_view_menu = False

    w_cat = hello_imgui.DockableWindow()
    w_cat.label = "CAT & Nexus Bridge"
    w_cat.dock_space_name = "RightBottomDock"
    w_cat.include_in_view_menu = False

    w_dbg = hello_imgui.DockableWindow()
    w_dbg.label = "ATU Hardware Debug (ESP32-C3)"
    w_dbg.dock_space_name = "RightBottomDock"
    w_dbg.is_visible = False
    w_dbg.include_in_view_menu = False

    w_zynq = hello_imgui.DockableWindow()
    w_zynq.label = "Zynq-7000 Link & Audio"
    w_zynq.dock_space_name = "RightBottomDock"
    w_zynq.include_in_view_menu = False

    w_cw = hello_imgui.DockableWindow()
    w_cw.label = "CW Keyer"
    w_cw.dock_space_name = "RightBottomDock"
    w_cw.include_in_view_menu = False

    return [w_vfo, w_pan, w_tune, w_dsp, w_zynq, w_cw, w_cat, w_dbg]


if __name__ == "__main__":
    runner_params = hello_imgui.RunnerParams()
    runner_params.app_window_params.window_title = "Hyperion SDR-100 — Control Head & 7x7 ATU"
    runner_params.app_window_params.window_geometry.size = (1520, 920)
    runner_params.fps_idling.fps_idle = 60.0

    runner_params.imgui_window_params.default_imgui_window_type = (
        hello_imgui.DefaultImGuiWindowType.provide_full_screen_dock_space
    )
    runner_params.imgui_window_params.enable_viewports = True
    runner_params.imgui_window_params.show_menu_bar = True
    runner_params.callbacks.show_menus = draw_menu_bar
    runner_params.callbacks.show_gui = gui

    runner_params.docking_params.docking_splits = create_default_docking_splits()
    runner_params.docking_params.dockable_windows = create_dockable_windows()

    addons = immapp.AddOnsParams()
    addons.with_implot = True

    zynq_link.start()
    zynq_audio.start()
    try:
        immapp.run(runner_params, addons)
    finally:
        zynq_audio.stop()
        zynq_link.stop()
        rigctld_server.stop()
        cat_server.disconnect()
        atu_link.disconnect()