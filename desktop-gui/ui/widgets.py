import math

from imgui_bundle import imgui  # type: ignore[import-not-found]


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

    if active:
        io = imgui.get_io()
        delta_px = -io.mouse_delta.y + io.mouse_delta.x * 0.5
        if abs(delta_px) > 0.0:
            new_val = max(v_min, min(v_max, new_val + delta_px * drag_step))
            changed = True

    if hovered:
        wheel = imgui.get_io().mouse_wheel
        if wheel != 0.0:
            new_val = max(v_min, min(v_max, new_val + wheel * wheel_step))
            changed = True

    radius = diameter * 0.5
    center = imgui.ImVec2(knob_pos.x + radius, knob_pos.y + radius)

    arc_r = radius - 2.5
    a_start = math.radians(135.0)
    a_end = math.radians(405.0)

    if endless_encoder:
        ring_alpha = 0.75 if (hovered or active) else 0.40
        draw_list.add_circle(
            center,
            arc_r,
            imgui.get_color_u32(imgui.ImVec4(accent.x, accent.y, accent.z, ring_alpha)),
            48,
            2.2,
        )
        angle = ((new_val * 1000.0) % 50.0) / 50.0 * (2.0 * math.pi) - math.pi * 0.5
    else:
        draw_list.path_arc_to(center, arc_r, a_start, a_end, 32)
        draw_list.path_stroke(imgui.get_color_u32(imgui.ImVec4(0.18, 0.22, 0.28, 1.0)), thickness=2.5)

        frac = (new_val - v_min) / max(v_max - v_min, 1e-6)
        angle = a_start + frac * (a_end - a_start)
        if frac > 0.005:
            draw_list.path_arc_to(center, arc_r, a_start, angle, 32)
            draw_list.path_stroke(imgui.get_color_u32(accent), thickness=2.8)

    body_r = radius - 6.5
    knurl_count = 36 if endless_encoder else 28
    for k in range(knurl_count):
        ka = (2.0 * math.pi * k / knurl_count) + (angle if endless_encoder else 0.0)
        p0 = imgui.ImVec2(center.x + math.cos(ka) * (body_r - 1.5), center.y + math.sin(ka) * (body_r - 1.5))
        p1 = imgui.ImVec2(center.x + math.cos(ka) * (body_r + 1.4), center.y + math.sin(ka) * (body_r + 1.4))
        ridge_col = imgui.ImVec4(0.46, 0.52, 0.60, 0.90) if (k % 2 == 0) else imgui.ImVec4(0.16, 0.19, 0.24, 0.90)
        draw_list.add_line(p0, p1, imgui.get_color_u32(ridge_col), 1.4)

    draw_list.add_circle_filled(center, body_r, imgui.get_color_u32(imgui.ImVec4(0.24, 0.28, 0.34, 1.0)), 48)
    face_col = imgui.ImVec4(0.32, 0.37, 0.44, 1.0) if (hovered or active) else imgui.ImVec4(0.28, 0.32, 0.39, 1.0)
    draw_list.add_circle_filled(center, body_r - 2.2, imgui.get_color_u32(face_col), 48)
    draw_list.add_circle(center, body_r - 2.2, imgui.get_color_u32(imgui.ImVec4(0.55, 0.62, 0.70, 0.45)), 48, 1.0)

    draw_list.path_arc_to(center, body_r - 4.0, math.radians(200.0), math.radians(310.0), 20)
    draw_list.path_stroke(imgui.get_color_u32(imgui.ImVec4(0.85, 0.90, 0.96, 0.22)), thickness=1.5)

    if endless_encoder:
        dimple_dist = body_r * 0.56
        dimple_r = max(5.0, body_r * 0.23)
        d_center = imgui.ImVec2(
            center.x + math.cos(angle) * dimple_dist,
            center.y + math.sin(angle) * dimple_dist,
        )
        draw_list.add_circle_filled(d_center, dimple_r, imgui.get_color_u32(imgui.ImVec4(0.11, 0.13, 0.17, 1.0)), 24)
        draw_list.add_circle(d_center, dimple_r, imgui.get_color_u32(accent), 24, 1.3)
    else:
        p_in = imgui.ImVec2(center.x + math.cos(angle) * (body_r * 0.35), center.y + math.sin(angle) * (body_r * 0.35))
        p_out = imgui.ImVec2(center.x + math.cos(angle) * (body_r - 2.5), center.y + math.sin(angle) * (body_r - 2.5))
        draw_list.add_line(p_in, p_out, imgui.get_color_u32(accent), 2.6)

    val_str = fmt % new_val
    val_sz = imgui.calc_text_size(val_str)
    draw_list.add_text(
        imgui.ImVec2(start_pos.x + (box_w - val_sz.x) * 0.5, knob_pos.y + diameter + 3.0),
        imgui.get_color_u32(accent),
        val_str,
    )

    imgui.set_cursor_screen_pos(start_pos)
    imgui.dummy(imgui.ImVec2(box_w, diameter + 36.0))
    imgui.end_group()
    return changed, new_val