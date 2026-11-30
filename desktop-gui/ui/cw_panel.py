from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import state, zynq_audio

CW_MACROS = [
    ("CQ", "CQ CQ DE HYPERION K"),
    ("5NN", "5NN 5NN TU"),
    ("73", "73 DE HYPERION SK"),
    ("TEST", "VVV TEST HYPERION"),
]


def draw_cw_panel():
    """Renders the dockable/floating hardware CW keyer & memory macro window (UDP 50005)."""
    if not state.win_cw:
        return

    expanded, state.win_cw = imgui.begin("CW Keyer", state.win_cw)
    if expanded:
        imgui.set_next_item_width(135)
        wpm_changed, state.cw_wpm = imgui.slider_int("##CWWpm", state.cw_wpm, 5, 50, format="%d WPM")
        imgui.same_line()
        imgui.set_next_item_width(-1)
        tone_changed, state.cw_sidetone_hz = imgui.slider_int(
            "##CWTone", state.cw_sidetone_hz, 400, 950, format="Tone: %d Hz"
        )
        if wpm_changed or tone_changed:
            zynq_audio.sync_cw_config()

        # Quick CW Memory Macros
        for idx, (label, macro_text) in enumerate(CW_MACROS):
            if idx > 0:
                imgui.same_line()
            if imgui.small_button(label):
                state.cw_text_buffer = macro_text
                zynq_audio.send_cw_text(macro_text)

        imgui.set_next_item_width(-1)
        enter_pressed, state.cw_text_buffer = imgui.input_text(
            "##CWText",
            state.cw_text_buffer,
            imgui.InputTextFlags_.enter_returns_true,
        )
        if enter_pressed:
            zynq_audio.send_cw_text(state.cw_text_buffer)

        if imgui.button("Send CW", size=imgui.ImVec2(85, 26)):
            zynq_audio.send_cw_text(state.cw_text_buffer)
        imgui.same_line()
        if imgui.button("Abort", size=imgui.ImVec2(65, 26)):
            zynq_audio.abort_cw()
        imgui.same_line()

        # Hold-to-key straight key
        if state.cw_manual_key_down:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.85, 0.45, 0.12, 1.0))
        imgui.button("Hold KEY", size=imgui.ImVec2(-1, 26))
        if state.cw_manual_key_down:
            imgui.pop_style_color()

        is_held = imgui.is_item_active()
        if is_held != state.cw_manual_key_down:
            state.cw_manual_key_down = is_held
            zynq_audio.set_cw_key_down(is_held)

        imgui.text_disabled(f"CW Events Sent: {zynq_audio.cw_packets_tx}")

    imgui.end()