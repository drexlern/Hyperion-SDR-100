from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import state, zynq_audio, zynq_link

_out_devs, _in_devs = zynq_audio.list_audio_devices()


def draw_zynq_panel():
    """Renders the dockable/floating Zynq-7000 UDP telemetry & PCM audio routing window."""
    global _out_devs, _in_devs
    if not state.win_zynq:
        return

    expanded, state.win_zynq = imgui.begin("Zynq-7000 Link & Audio", state.win_zynq)
    if expanded:
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "SO-C NETWORK TELEMETRY (UDP 50001–50002)")
        imgui.set_next_item_width(145)
        _, state.zynq_ip = imgui.input_text("##ZynqIP", state.zynq_ip)
        imgui.same_line()
        if imgui.button("Apply IP", size=imgui.ImVec2(75, 0)):
            zynq_link.start(state.zynq_ip)
            zynq_audio.start(state.zynq_ip)

        status_col = (
            imgui.ImVec4(0.20, 0.92, 0.48, 1.0)
            if zynq_link.connected
            else imgui.ImVec4(0.75, 0.75, 0.75, 1.0)
        )
        imgui.text_colored(status_col, zynq_link.status_msg)
        imgui.text_disabled(
            f"FFT RX: {zynq_link.packets_rx}  |  Dropped: {zynq_link.dropped_packets}"
        )

        imgui.spacing()
        imgui.separator()
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "24 kHz PCM AUDIO (UDP 50003–50004)")

        aud_changed, state.audio_enabled = imgui.checkbox("Enable PC Audio I/O", state.audio_enabled)
        imgui.same_line()
        if imgui.small_button("Refresh Devices"):
            _out_devs, _in_devs = zynq_audio.list_audio_devices()

        if aud_changed:
            zynq_audio.restart_audio_streams()

        if _out_devs:
            out_labels = ["Default Speaker / Headphones"] + [label for _, label in _out_devs]
            out_ids = [-1] + [dev_id for dev_id, _ in _out_devs]
            cur_out_idx = out_ids.index(state.audio_out_device) if state.audio_out_device in out_ids else 0
            imgui.set_next_item_width(-1)
            changed_out, new_out_idx = imgui.combo("##OutDev", cur_out_idx, out_labels)
            if changed_out:
                state.audio_out_device = out_ids[new_out_idx]
                zynq_audio.restart_audio_streams()

        if _in_devs:
            in_labels = ["Default Mic / VAC Input"] + [label for _, label in _in_devs]
            in_ids = [-1] + [dev_id for dev_id, _ in _in_devs]
            cur_in_idx = in_ids.index(state.audio_in_device) if state.audio_in_device in in_ids else 0
            imgui.set_next_item_width(-1)
            changed_in, new_in_idx = imgui.combo("##InDev", cur_in_idx, in_labels)
            if changed_in:
                state.audio_in_device = in_ids[new_in_idx]
                zynq_audio.restart_audio_streams()

        imgui.text_disabled(
            f"{zynq_audio.audio_status}  |  RX: {zynq_audio.rx_audio_frames}  TX: {zynq_audio.tx_audio_frames}"
        )

    imgui.end()