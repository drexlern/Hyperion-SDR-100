from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import cat_server, rigctld_server, state

_cat_ports = cat_server.list_available_ports()
_cat_port_idx = 0
_baud_options = [9600, 19200, 38400, 57600, 115200]
_baud_labels = ["9600", "19200", "38400", "57600", "115200"]
_baud_idx = 2  # Default 38400 baud
_rigctl_port = 4532


def draw_cat_bridge_panel():
    """Renders the dockable/floating Nexus, WSJT-X, N3FJP, and Fldigi CAT control panel."""
    global _cat_ports, _cat_port_idx, _baud_idx, _rigctl_port

    if not state.win_cat_bridge:
        return

    expanded, state.win_cat_bridge = imgui.begin("CAT & Nexus Bridge", state.win_cat_bridge)
    if expanded:
        # 1. TCP rigctld Server (Zero-driver direct connection for Nexus / WSJT-X)
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "HAMLIB TCP rigctld (NEXUS DIRECT)")
        imgui.separator()

        imgui.set_next_item_width(110)
        _, _rigctl_port = imgui.input_int("Port##RigctlPort", _rigctl_port, step=0)
        _rigctl_port = max(1024, min(65535, _rigctl_port))

        imgui.same_line(spacing=16)
        if rigctld_server.running:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.2, 0.2, 1.0))
            if imgui.button("Stop TCP", size=imgui.ImVec2(96, 0)):
                rigctld_server.stop()
            imgui.pop_style_color()
        else:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.6, 0.3, 1.0))
            if imgui.button("Start TCP", size=imgui.ImVec2(96, 0)):
                rigctld_server.start("127.0.0.1", _rigctl_port)
            imgui.pop_style_color()

        tcp_col = (
            imgui.ImVec4(0.2, 0.9, 0.4, 1.0)
            if rigctld_server.running
            else imgui.ImVec4(0.7, 0.7, 0.7, 1.0)
        )
        imgui.text_colored(
            tcp_col,
            f"{rigctld_server.status_msg}  |  Clients: {rigctld_server.client_count}",
        )
        imgui.text_colored(imgui.ImVec4(0.65, 0.75, 0.85, 1.0), f"Last TCP Cmd: {rigctld_server.last_cmd}")
        if rigctld_server.last_error:
            imgui.text_colored(imgui.ImVec4(1.0, 0.35, 0.25, 1.0), rigctld_server.last_error)

        imgui.spacing()
        imgui.separator()

        # 2. Virtual Serial COM Port Server (com0com Kenwood TS-2000)
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "VIRTUAL COM CAT (com0com / TS-2000)")
        imgui.separator()

        imgui.set_next_item_width(105)
        if _cat_ports:
            _cat_port_idx = min(_cat_port_idx, len(_cat_ports) - 1)
            _, _cat_port_idx = imgui.combo("##CatPort", _cat_port_idx, _cat_ports)
        else:
            imgui.combo("##CatPort", 0, ["No Ports"])

        imgui.same_line()
        if imgui.button("Refresh##Cat", size=imgui.ImVec2(64, 0)):
            _cat_ports = cat_server.list_available_ports()

        imgui.same_line()
        if cat_server.connected:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.2, 0.2, 1.0))
            if imgui.button("Stop COM", size=imgui.ImVec2(88, 0)):
                cat_server.disconnect()
            imgui.pop_style_color()
        else:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.6, 0.3, 1.0))
            if imgui.button("Start COM", size=imgui.ImVec2(88, 0)) and _cat_ports:
                cat_server.connect(_cat_ports[_cat_port_idx], _baud_options[_baud_idx])
            imgui.pop_style_color()

        imgui.set_next_item_width(105)
        _, _baud_idx = imgui.combo("Baud##CatBaud", _baud_idx, _baud_labels)

        ser_col = (
            imgui.ImVec4(0.2, 0.9, 0.4, 1.0)
            if cat_server.connected
            else imgui.ImVec4(0.7, 0.7, 0.7, 1.0)
        )
        imgui.text_colored(ser_col, cat_server.status_msg)
        imgui.text_colored(imgui.ImVec4(0.65, 0.75, 0.85, 1.0), f"Last COM Cmd: {cat_server.last_cmd}")

        _, cat_server.rts_ptt_enabled = imgui.checkbox("RTS -> PTT (CTS)", cat_server.rts_ptt_enabled)
        imgui.same_line(spacing=18)
        _, cat_server.dtr_ptt_enabled = imgui.checkbox("DTR -> PTT (DSR)", cat_server.dtr_ptt_enabled)

        if cat_server.last_error:
            imgui.text_colored(imgui.ImVec4(1.0, 0.35, 0.25, 1.0), cat_server.last_error)

    imgui.end()