from imgui_bundle import imgui  # type: ignore[import-not-found]
from state import C_VALUES, L_VALUES, atu_link, state
from ui.widgets import draw_relay_tile

_available_ports = atu_link.list_available_ports()
_selected_port_idx = 0


def draw_atu_debug_panel():
    """Renders the dockable/floating ESP32-C3 COM link and U4/U5/K16 relay debug window."""
    global _available_ports, _selected_port_idx

    if not state.win_atu_debug:
        return

    expanded, state.win_atu_debug = imgui.begin("ATU Hardware Debug (ESP32-C3)", state.win_atu_debug)
    if expanded:
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "SERIAL LINK & 25 kHz MEMORY")
        imgui.separator()

        imgui.set_next_item_width(120)
        if _available_ports:
            _selected_port_idx = min(_selected_port_idx, len(_available_ports) - 1)
            _, _selected_port_idx = imgui.combo(
                "##ComPort", _selected_port_idx, _available_ports
            )
        else:
            imgui.combo("##ComPort", 0, ["No Ports"])

        imgui.same_line()
        if imgui.button("Refresh", size=imgui.ImVec2(68, 0)):
            _available_ports = atu_link.list_available_ports()

        imgui.same_line()
        if atu_link.connected:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.75, 0.2, 0.2, 1.0))
            if imgui.button("Disconnect", size=imgui.ImVec2(98, 0)):
                atu_link.disconnect()
            imgui.pop_style_color()
        else:
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0.15, 0.6, 0.3, 1.0))
            if imgui.button("Connect", size=imgui.ImVec2(98, 0)) and _available_ports:
                atu_link.connect(_available_ports[_selected_port_idx])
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
        imgui.separator()
        imgui.text_colored(imgui.ImVec4(0.45, 0.80, 1.0, 1.0), "RELAY MATRIX OVERRIDE (U4 / U5 / K16)")
        imgui.separator()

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
        tile_w = max(38.0, (avail_w - 6 * 5.0) / 7.0)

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

    imgui.end()