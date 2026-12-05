#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui.py - Pythonista-compatible UI Module

提供与Pythonista完全兼容的UI组件和API。
支持创建原生iOS界面，包括Button、Label、TextField、ImageView等组件。

示例:
    import ui
    
    v = ui.View()
    v.background_color = 'white'
    v.frame = (0, 0, 400, 600)
    
    btn = ui.Button()
    btn.frame = (100, 100, 200, 50)
    btn.title = "点击我"
    btn.action = lambda sender: print("按钮被点击")
    
    v.add_subview(btn)
    v.present('sheet')
"""

import ctypes
import sys
import uuid
from typing import Tuple, Optional, Callable, List
from io import BytesIO

# ==================== 初始化ctypes库 ====================

_lib = None
_callbacks = {}  # 存储Python回调函数

def _init_lib():
    """初始化Swift桥接库"""
    global _lib
    if _lib is not None:
        return _lib
    
    try:
        # 加载主程序符号表
        _lib = ctypes.CDLL(None)
        
        # ==================== 视图创建函数 ====================
        _lib.ui_create_view.restype = ctypes.c_void_p
        _lib.ui_create_view.argtypes = []
        
        _lib.ui_create_button.restype = ctypes.c_void_p
        _lib.ui_create_button.argtypes = []
        
        _lib.ui_create_label.restype = ctypes.c_void_p
        _lib.ui_create_label.argtypes = []
        
        _lib.ui_create_textfield.restype = ctypes.c_void_p
        _lib.ui_create_textfield.argtypes = []
        
        _lib.ui_create_imageview.restype = ctypes.c_void_p
        _lib.ui_create_imageview.argtypes = []
        
        _lib.ui_create_textview.restype = ctypes.c_void_p
        _lib.ui_create_textview.argtypes = []
        
        _lib.ui_create_activity_indicator.restype = ctypes.c_void_p
        _lib.ui_create_activity_indicator.argtypes = []
        
        _lib.ui_create_table_view.restype = ctypes.c_void_p
        _lib.ui_create_table_view.argtypes = []
        
        _lib.ui_create_web_view.restype = ctypes.c_void_p
        _lib.ui_create_web_view.argtypes = []
        
        _lib.ui_create_switch.restype = ctypes.c_void_p
        _lib.ui_create_switch.argtypes = []
        
        _lib.ui_create_slider.restype = ctypes.c_void_p
        _lib.ui_create_slider.argtypes = []
        
        _lib.ui_create_segmented_control.restype = ctypes.c_void_p
        _lib.ui_create_segmented_control.argtypes = []
        
        _lib.ui_create_date_picker.restype = ctypes.c_void_p
        _lib.ui_create_date_picker.argtypes = []
        
        _lib.ui_create_scroll_view.restype = ctypes.c_void_p
        _lib.ui_create_scroll_view.argtypes = []

        _lib.ui_create_progress_view.restype = ctypes.c_void_p
        _lib.ui_create_progress_view.argtypes = []

        _lib.ui_create_stepper.restype = ctypes.c_void_p
        _lib.ui_create_stepper.argtypes = []

        # ==================== 视图操作函数 ====================
        _lib.ui_destroy_view.restype = None
        _lib.ui_destroy_view.argtypes = [ctypes.c_char_p]
        
        _lib.ui_add_subview.restype = None
        _lib.ui_add_subview.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_remove_from_superview.restype = None
        _lib.ui_remove_from_superview.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_needs_display.restype = None
        _lib.ui_set_needs_display.argtypes = [ctypes.c_char_p]
        
        _lib.ui_bring_to_front.restype = None
        _lib.ui_bring_to_front.argtypes = [ctypes.c_char_p]
        
        _lib.ui_send_to_back.restype = None
        _lib.ui_send_to_back.argtypes = [ctypes.c_char_p]
        
        # ==================== 属性设置函数 ====================
        _lib.ui_set_frame.restype = None
        _lib.ui_set_frame.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_get_frame.restype = None
        _lib.ui_get_frame.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_set_background_color.restype = None
        _lib.ui_set_background_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_alpha.restype = None
        _lib.ui_set_alpha.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_get_alpha.restype = ctypes.c_double
        _lib.ui_get_alpha.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_hidden.restype = None
        _lib.ui_set_hidden.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_get_hidden.restype = ctypes.c_int32
        _lib.ui_get_hidden.argtypes = [ctypes.c_char_p]

        _lib.ui_set_center.restype = None
        _lib.ui_set_center.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.ui_get_center.restype = None
        _lib.ui_get_center.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]

        _lib.ui_set_tint_color.restype = None
        _lib.ui_set_tint_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_corner_radius.restype = None
        _lib.ui_set_corner_radius.argtypes = [ctypes.c_char_p, ctypes.c_double]
        
        _lib.ui_set_border_width.restype = None
        _lib.ui_set_border_width.argtypes = [ctypes.c_char_p, ctypes.c_double]
        
        _lib.ui_set_border_color.restype = None
        _lib.ui_set_border_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_content_mode.restype = None
        _lib.ui_set_content_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_user_interaction_enabled.restype = None
        _lib.ui_set_user_interaction_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_multiple_touch_enabled.restype = None
        _lib.ui_set_multiple_touch_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_transform.restype = None
        _lib.ui_set_transform.argtypes = [ctypes.c_char_p] + [ctypes.c_double] * 6
        
        if hasattr(_lib, 'ui_set_autoresizing_mask'):
            _lib.ui_set_autoresizing_mask.restype = None
            _lib.ui_set_autoresizing_mask.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
        
        # ==================== Button函数 ====================
        _lib.ui_set_button_title.restype = None
        _lib.ui_set_button_title.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_get_button_title.restype = ctypes.c_void_p
        _lib.ui_get_button_title.argtypes = [ctypes.c_char_p]
        
        # ==================== Button扩展函数 ====================
        _lib.ui_set_button_title_color.restype = None
        _lib.ui_set_button_title_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_button_enabled.restype = None
        _lib.ui_set_button_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_button_image.restype = None
        _lib.ui_set_button_image.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32]
        
        _lib.ui_set_button_background_image.restype = None
        _lib.ui_set_button_background_image.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32]
        
        # ==================== Label函数 ====================
        _lib.ui_set_label_text.restype = None
        _lib.ui_set_label_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_get_label_text.restype = ctypes.c_void_p
        _lib.ui_get_label_text.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_label_text_color.restype = None
        _lib.ui_set_label_text_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_label_alignment.restype = None
        _lib.ui_set_label_alignment.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_label_number_of_lines.restype = None
        _lib.ui_set_label_number_of_lines.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_label_line_break_mode.restype = None
        _lib.ui_set_label_line_break_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_label_adjusts_font_size_to_fit.restype = None
        _lib.ui_set_label_adjusts_font_size_to_fit.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_label_minimum_scale_factor.restype = None
        _lib.ui_set_label_minimum_scale_factor.argtypes = [ctypes.c_char_p, ctypes.c_double]
        
        # ==================== TextField函数 ====================
        _lib.ui_set_textfield_text.restype = None
        _lib.ui_set_textfield_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_get_textfield_text.restype = ctypes.c_void_p
        _lib.ui_get_textfield_text.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_textfield_placeholder.restype = None
        _lib.ui_set_textfield_placeholder.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_set_textfield_text_color.restype = None
        _lib.ui_set_textfield_text_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_textfield_alignment.restype = None
        _lib.ui_set_textfield_alignment.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_textfield_secure.restype = None
        _lib.ui_set_textfield_secure.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_textfield_keyboard_type.restype = None
        _lib.ui_set_textfield_keyboard_type.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        # ==================== ImageView函数 ====================
        _lib.ui_set_imageview_image.restype = None
        _lib.ui_set_imageview_image.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32]
        
        _lib.ui_set_imageview_content_mode.restype = None
        _lib.ui_set_imageview_content_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_imageview_load_from_url.restype = None
        _lib.ui_imageview_load_from_url.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_set_textview_text.restype = None
        _lib.ui_set_textview_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_get_textview_text.restype = ctypes.c_void_p
        _lib.ui_get_textview_text.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_textview_editable.restype = None
        _lib.ui_set_textview_editable.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_textview_selectable.restype = None
        _lib.ui_set_textview_selectable.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_textview_text_color.restype = None
        _lib.ui_set_textview_text_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_set_activity_indicator_animating.restype = None
        _lib.ui_set_activity_indicator_animating.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_activity_indicator_style.restype = None
        _lib.ui_set_activity_indicator_style.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_activity_indicator_hides_when_stopped.restype = None
        _lib.ui_set_activity_indicator_hides_when_stopped.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_table_view_rows.restype = None
        _lib.ui_set_table_view_rows.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_table_view_reload.restype = None
        _lib.ui_table_view_reload.argtypes = [ctypes.c_char_p]
        
        _lib.ui_web_view_load_url.restype = None
        _lib.ui_web_view_load_url.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_web_view_load_html.restype = None
        _lib.ui_web_view_load_html.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_web_view_go_back.restype = None
        _lib.ui_web_view_go_back.argtypes = [ctypes.c_char_p]
        
        _lib.ui_web_view_go_forward.restype = None
        _lib.ui_web_view_go_forward.argtypes = [ctypes.c_char_p]
        
        _lib.ui_web_view_reload.restype = None
        _lib.ui_web_view_reload.argtypes = [ctypes.c_char_p]
        
        _lib.ui_web_view_stop.restype = None
        _lib.ui_web_view_stop.argtypes = [ctypes.c_char_p]
        
        _lib.ui_web_view_eval_js.restype = None
        _lib.ui_web_view_eval_js.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        
        # ==================== Switch函数 ====================
        _lib.ui_set_switch_value.restype = None
        _lib.ui_set_switch_value.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_get_switch_value.restype = ctypes.c_int32
        _lib.ui_get_switch_value.argtypes = [ctypes.c_char_p]
        
        # ==================== Slider函数 ====================
        _lib.ui_set_slider_value.restype = None
        _lib.ui_set_slider_value.argtypes = [ctypes.c_char_p, ctypes.c_float]
        
        _lib.ui_get_slider_value.restype = ctypes.c_float
        _lib.ui_get_slider_value.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_slider_continuous.restype = None
        _lib.ui_set_slider_continuous.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        # ==================== SegmentedControl函数 ====================
        _lib.ui_set_segmented_control_segments.restype = None
        _lib.ui_set_segmented_control_segments.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        
        _lib.ui_set_segmented_control_selected_index.restype = None
        _lib.ui_set_segmented_control_selected_index.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_get_segmented_control_selected_index.restype = ctypes.c_int32
        _lib.ui_get_segmented_control_selected_index.argtypes = [ctypes.c_char_p]
        
        # ==================== DatePicker函数 ====================
        _lib.ui_set_date_picker_date.restype = None
        _lib.ui_set_date_picker_date.argtypes = [ctypes.c_char_p, ctypes.c_double]
        
        _lib.ui_get_date_picker_date.restype = ctypes.c_double
        _lib.ui_get_date_picker_date.argtypes = [ctypes.c_char_p]
        
        _lib.ui_set_date_picker_mode.restype = None
        _lib.ui_set_date_picker_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_scroll_view_content_size.restype = None
        _lib.ui_set_scroll_view_content_size.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_get_scroll_view_content_size.restype = None
        _lib.ui_get_scroll_view_content_size.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_set_scroll_view_content_offset.restype = None
        _lib.ui_set_scroll_view_content_offset.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_get_scroll_view_content_offset.restype = None
        _lib.ui_get_scroll_view_content_offset.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_set_scroll_view_bounces.restype = None
        _lib.ui_set_scroll_view_bounces.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        _lib.ui_set_scroll_view_content_inset.restype = None
        _lib.ui_set_scroll_view_content_inset.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_get_scroll_view_content_inset.restype = None
        _lib.ui_get_scroll_view_content_inset.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_set_scroll_view_paging_enabled.restype = None
        _lib.ui_set_scroll_view_paging_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        if hasattr(_lib, 'ui_set_date_picker_enabled'):
            _lib.ui_set_date_picker_enabled.restype = None
            _lib.ui_set_date_picker_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        if hasattr(_lib, 'ui_get_date_picker_enabled'):
            _lib.ui_get_date_picker_enabled.restype = ctypes.c_int32
            _lib.ui_get_date_picker_enabled.argtypes = [ctypes.c_char_p]
        
        if hasattr(_lib, 'ui_set_scroll_view_scroll_enabled'):
            _lib.ui_set_scroll_view_scroll_enabled.restype = None
            _lib.ui_set_scroll_view_scroll_enabled.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        if hasattr(_lib, 'ui_get_scroll_view_scroll_enabled'):
            _lib.ui_get_scroll_view_scroll_enabled.restype = ctypes.c_int32
            _lib.ui_get_scroll_view_scroll_enabled.argtypes = [ctypes.c_char_p]
        if hasattr(_lib, 'ui_set_scroll_view_always_bounce_horizontal'):
            _lib.ui_set_scroll_view_always_bounce_horizontal.restype = None
            _lib.ui_set_scroll_view_always_bounce_horizontal.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        if hasattr(_lib, 'ui_get_scroll_view_always_bounce_horizontal'):
            _lib.ui_get_scroll_view_always_bounce_horizontal.restype = ctypes.c_int32
            _lib.ui_get_scroll_view_always_bounce_horizontal.argtypes = [ctypes.c_char_p]
        if hasattr(_lib, 'ui_set_scroll_view_always_bounce_vertical'):
            _lib.ui_set_scroll_view_always_bounce_vertical.restype = None
            _lib.ui_set_scroll_view_always_bounce_vertical.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        if hasattr(_lib, 'ui_get_scroll_view_always_bounce_vertical'):
            _lib.ui_get_scroll_view_always_bounce_vertical.restype = ctypes.c_int32
            _lib.ui_get_scroll_view_always_bounce_vertical.argtypes = [ctypes.c_char_p]
        
        _lib.ui_scroll_view_scroll_to.restype = None
        _lib.ui_scroll_view_scroll_to.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        
        # ==================== Font函数 ====================
        _lib.ui_set_font.restype = None
        _lib.ui_set_font.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        
        # ==================== 回调函数 ====================
        _lib.ui_register_callback.restype = None
        _lib.ui_register_callback.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        
        # ==================== Present/Dismiss函数 ====================
        _lib.ui_set_presentation_title.restype = None
        _lib.ui_set_presentation_title.argtypes = [ctypes.c_char_p, ctypes.c_char_p]

        _lib.ui_present_view.restype = None
        # 第三个参数是可选的指针，ctypes.c_char_p 可以接受 None
        _lib.ui_present_view.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        
        if hasattr(_lib, 'ui_set_present_options'):
            _lib.ui_set_present_options.restype = None
            _lib.ui_set_present_options.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32]
        
        _lib.ui_dismiss_view.restype = None
        _lib.ui_dismiss_view.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        
        if hasattr(_lib, 'ui_get_ui_style'):
            _lib.ui_get_ui_style.restype = ctypes.c_void_p
            _lib.ui_get_ui_style.argtypes = []
        
        if hasattr(_lib, 'ui_close_all'):
            _lib.ui_close_all.restype = None
            _lib.ui_close_all.argtypes = [ctypes.c_int32]
        
        # ==================== 工具函数 ====================
        _lib.ui_get_screen_size.restype = None
        _lib.ui_get_screen_size.argtypes = [ctypes.POINTER(ctypes.c_double)]
        if hasattr(_lib, 'ui_get_keyboard_frame'):
            _lib.ui_get_keyboard_frame.restype = None
            _lib.ui_get_keyboard_frame.argtypes = [ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_convert_point.restype = None
        _lib.ui_convert_point.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_char_p, ctypes.c_char_p,
                                          ctypes.POINTER(ctypes.c_double)]
        _lib.ui_convert_rect.restype = None
        _lib.ui_convert_rect.argtypes = [ctypes.c_double] * 4 + [ctypes.c_char_p, ctypes.c_char_p,
                                                                  ctypes.POINTER(ctypes.c_double)]
        _lib.ui_measure_string.restype = None
        _lib.ui_measure_string.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_char_p, ctypes.c_double,
                                           ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        
        _lib.ui_free_string.restype = None
        _lib.ui_free_string.argtypes = [ctypes.c_void_p]
        
        if hasattr(_lib, 'ui_resolve_semantic_color'):
            _lib.ui_resolve_semantic_color.restype = None
            _lib.ui_resolve_semantic_color.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        
        # 手势识别器（Pythonista 兼容）
        if hasattr(_lib, 'ui_create_tap_gesture_recognizer'):
            _lib.ui_create_tap_gesture_recognizer.restype = ctypes.c_void_p
            _lib.ui_create_tap_gesture_recognizer.argtypes = []
            _lib.ui_create_pan_gesture_recognizer.restype = ctypes.c_void_p
            _lib.ui_create_pan_gesture_recognizer.argtypes = []
            _lib.ui_create_pinch_gesture_recognizer.restype = ctypes.c_void_p
            _lib.ui_create_pinch_gesture_recognizer.argtypes = []
            _lib.ui_create_swipe_gesture_recognizer.restype = ctypes.c_void_p
            _lib.ui_create_swipe_gesture_recognizer.argtypes = []
            _lib.ui_create_long_press_gesture_recognizer.restype = ctypes.c_void_p
            _lib.ui_create_long_press_gesture_recognizer.argtypes = []
            _lib.ui_gesture_add_to_view.restype = None
            _lib.ui_gesture_add_to_view.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
            _lib.ui_gesture_set_tap_number_of_taps_required.restype = None
            _lib.ui_gesture_set_tap_number_of_taps_required.argtypes = [ctypes.c_char_p, ctypes.c_int32]
            _lib.ui_gesture_set_tap_number_of_touches_required.restype = None
            _lib.ui_gesture_set_tap_number_of_touches_required.argtypes = [ctypes.c_char_p, ctypes.c_int32]
            _lib.ui_gesture_set_swipe_direction.restype = None
            _lib.ui_gesture_set_swipe_direction.argtypes = [ctypes.c_char_p, ctypes.c_int32]
            _lib.ui_gesture_set_long_press_minimum_press_duration.restype = None
            _lib.ui_gesture_set_long_press_minimum_press_duration.argtypes = [ctypes.c_char_p, ctypes.c_double]
        
        if hasattr(_lib, 'ui_animate'):
            _lib.ui_animate.restype = None
            _lib.ui_animate.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_char_p, ctypes.c_char_p]
        
        # ==================== Drawing 函数 ====================
        _lib.ui_draw_begin_image_context.restype = ctypes.c_int32
        _lib.ui_draw_begin_image_context.argtypes = [ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_end_image_context.restype = ctypes.c_void_p
        _lib.ui_draw_end_image_context.argtypes = []
        if hasattr(_lib, 'ui_draw_end_image_context_base64'):
            _lib.ui_draw_end_image_context_base64.restype = ctypes.c_void_p
            _lib.ui_draw_end_image_context_base64.argtypes = []
        _lib.ui_draw_cleanup_temp_path.restype = None
        _lib.ui_draw_cleanup_temp_path.argtypes = [ctypes.c_char_p]
        
        _lib.ui_draw_gstate_save.restype = None
        _lib.ui_draw_gstate_save.argtypes = []
        
        _lib.ui_draw_gstate_restore.restype = None
        _lib.ui_draw_gstate_restore.argtypes = []
        
        _lib.ui_draw_set_color.restype = None
        _lib.ui_draw_set_color.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_set_blend_mode.restype = None
        _lib.ui_draw_set_blend_mode.argtypes = [ctypes.c_int32]
        
        _lib.ui_draw_set_shadow.restype = None
        _lib.ui_draw_set_shadow.argtypes = [ctypes.c_double] * 7
        
        _lib.ui_draw_fill_rect.restype = None
        _lib.ui_draw_fill_rect.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_stroke_rect.restype = None
        _lib.ui_draw_stroke_rect.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_begin.restype = None
        _lib.ui_draw_path_begin.argtypes = []
        
        _lib.ui_draw_path_add_rect.restype = None
        _lib.ui_draw_path_add_rect.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_add_oval.restype = None
        _lib.ui_draw_path_add_oval.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_add_rounded_rect.restype = None
        _lib.ui_draw_path_add_rounded_rect.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_move_to.restype = None
        _lib.ui_draw_path_move_to.argtypes = [ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_line_to.restype = None
        _lib.ui_draw_path_line_to.argtypes = [ctypes.c_double, ctypes.c_double]
        
        _lib.ui_draw_path_close.restype = None
        _lib.ui_draw_path_close.argtypes = []
        
        _lib.ui_draw_path_fill.restype = None
        _lib.ui_draw_path_fill.argtypes = []
        
        _lib.ui_draw_path_stroke.restype = None
        _lib.ui_draw_path_stroke.argtypes = []
        
        _lib.ui_draw_path_set_line_width.restype = None
        _lib.ui_draw_path_set_line_width.argtypes = [ctypes.c_double]
        
        _lib.ui_draw_path_add_arc.restype = None
        _lib.ui_draw_path_add_arc.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double,
                                              ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        
        _lib.ui_draw_path_add_curve.restype = None
        _lib.ui_draw_path_add_curve.argtypes = [ctypes.c_double] * 6
        
        _lib.ui_draw_path_add_quad_curve.restype = None
        _lib.ui_draw_path_add_quad_curve.argtypes = [ctypes.c_double] * 4
        
        _lib.ui_draw_path_add_clip.restype = None
        _lib.ui_draw_path_add_clip.argtypes = []
        
        _lib.ui_draw_path_set_line_dash.restype = None
        _lib.ui_draw_path_set_line_dash.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_int32, ctypes.c_double]
        
        _lib.ui_draw_path_set_line_cap.restype = None
        _lib.ui_draw_path_set_line_cap.argtypes = [ctypes.c_int32]
        
        _lib.ui_draw_path_set_line_join.restype = None
        _lib.ui_draw_path_set_line_join.argtypes = [ctypes.c_int32]
        
        _lib.ui_draw_image.restype = None
        _lib.ui_draw_image.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                                       ctypes.c_void_p, ctypes.c_int32]
        
        _lib.ui_draw_string.restype = None
        _lib.ui_draw_string.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                                        ctypes.c_char_p, ctypes.c_double, ctypes.c_int32]

        # ==================== 新增桥接函数声明 ====================
        _lib.ui_set_clips_to_bounds.restype = None
        _lib.ui_set_clips_to_bounds.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_get_clips_to_bounds.restype = ctypes.c_int32
        _lib.ui_get_clips_to_bounds.argtypes = [ctypes.c_char_p]
        _lib.ui_size_to_fit.restype = None
        _lib.ui_size_to_fit.argtypes = [ctypes.c_char_p]
        _lib.ui_bring_subview_to_front.restype = None
        _lib.ui_bring_subview_to_front.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.ui_send_subview_to_back.restype = None
        _lib.ui_send_subview_to_back.argtypes = [ctypes.c_char_p, ctypes.c_char_p]

        _lib.ui_set_button_font.restype = None
        _lib.ui_set_button_font.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]

        _lib.ui_set_textfield_autocapitalization_type.restype = None
        _lib.ui_set_textfield_autocapitalization_type.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_textfield_autocorrection_type.restype = None
        _lib.ui_set_textfield_autocorrection_type.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_textfield_spellchecking_type.restype = None
        _lib.ui_set_textfield_spellchecking_type.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_textfield_clear_button_mode.restype = None
        _lib.ui_set_textfield_clear_button_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_textfield_return_key_type.restype = None
        _lib.ui_set_textfield_return_key_type.argtypes = [ctypes.c_char_p, ctypes.c_int32]

        _lib.ui_set_textview_font.restype = None
        _lib.ui_set_textview_font.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        _lib.ui_get_textview_selected_range.restype = None
        _lib.ui_get_textview_selected_range.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32)]
        _lib.ui_set_textview_selected_range.restype = None
        _lib.ui_set_textview_selected_range.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32]
        _lib.ui_get_textview_content_size.restype = None
        _lib.ui_get_textview_content_size.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.ui_get_textview_content_offset.restype = None
        _lib.ui_get_textview_content_offset.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.ui_set_textview_content_offset.restype = None
        _lib.ui_set_textview_content_offset.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.ui_set_textview_alignment.restype = None
        _lib.ui_set_textview_alignment.argtypes = [ctypes.c_char_p, ctypes.c_int32]

        _lib.ui_set_scroll_view_zoom_scale.restype = None
        _lib.ui_set_scroll_view_zoom_scale.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_get_scroll_view_zoom_scale.restype = ctypes.c_double
        _lib.ui_get_scroll_view_zoom_scale.argtypes = [ctypes.c_char_p]
        _lib.ui_set_scroll_view_min_zoom_scale.restype = None
        _lib.ui_set_scroll_view_min_zoom_scale.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_set_scroll_view_max_zoom_scale.restype = None
        _lib.ui_set_scroll_view_max_zoom_scale.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_set_scroll_view_shows_vertical_indicator.restype = None
        _lib.ui_set_scroll_view_shows_vertical_indicator.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_scroll_view_shows_horizontal_indicator.restype = None
        _lib.ui_set_scroll_view_shows_horizontal_indicator.argtypes = [ctypes.c_char_p, ctypes.c_int32]

        _lib.ui_set_table_view_editing.restype = None
        _lib.ui_set_table_view_editing.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_get_table_view_editing.restype = ctypes.c_int32
        _lib.ui_get_table_view_editing.argtypes = [ctypes.c_char_p]
        _lib.ui_set_table_view_row_height.restype = None
        _lib.ui_set_table_view_row_height.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_set_table_view_separator_color.restype = None
        _lib.ui_set_table_view_separator_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.ui_set_table_view_allows_selection.restype = None
        _lib.ui_set_table_view_allows_selection.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_set_table_view_allows_multiple_selection.restype = None
        _lib.ui_set_table_view_allows_multiple_selection.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.ui_get_table_view_selected_row.restype = None
        _lib.ui_get_table_view_selected_row.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32)]

        _lib.ui_set_progress_view_progress.restype = None
        _lib.ui_set_progress_view_progress.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_get_progress_view_progress.restype = ctypes.c_double
        _lib.ui_get_progress_view_progress.argtypes = [ctypes.c_char_p]
        _lib.ui_set_progress_view_tint_colors.restype = None
        _lib.ui_set_progress_view_tint_colors.argtypes = [ctypes.c_char_p,
            ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
            ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]

        _lib.ui_set_stepper_value.restype = None
        _lib.ui_set_stepper_value.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.ui_get_stepper_value.restype = ctypes.c_double
        _lib.ui_get_stepper_value.argtypes = [ctypes.c_char_p]
        _lib.ui_set_stepper_config.restype = None
        _lib.ui_set_stepper_config.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_int32, ctypes.c_int32]

        _lib.ui_image_crop.restype = ctypes.c_void_p
        _lib.ui_image_crop.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]

        return _lib
    except Exception as e:
        print(f"❌ [ui] 初始化失败: {e}")
        return None


# ==================== 辅助类 ====================

# 文本对齐常量
ALIGN_LEFT = 0
ALIGN_CENTER = 1
ALIGN_RIGHT = 2
ALIGN_JUSTIFIED = 3
ALIGN_NATURAL = 4

# Line break 常量 (Label)
LB_WORD_WRAP = 0
LB_CHAR_WRAP = 1
LB_CLIP = 2
LB_TRUNCATE_HEAD = 3
LB_TRUNCATE_TAIL = 4
LB_TRUNCATE_MIDDLE = 5

# 键盘类型常量
KEYBOARD_DEFAULT = 0
KEYBOARD_ASCII = 1
KEYBOARD_NUMBERS = 2
KEYBOARD_URL = 3
KEYBOARD_NUMBER_PAD = 4
KEYBOARD_PHONE_PAD = 5
KEYBOARD_NAME_PHONE_PAD = 6
KEYBOARD_EMAIL = 7
KEYBOARD_DECIMAL_PAD = 8
KEYBOARD_TWITTER = 9
KEYBOARD_WEB_SEARCH = 10

# 混合模式常量 (CoreGraphics)
BLEND_NORMAL = 0
BLEND_MULTIPLY = 1
BLEND_SCREEN = 2
BLEND_OVERLAY = 3
BLEND_DARKEN = 4
BLEND_LIGHTEN = 5
BLEND_COLOR_DODGE = 6
BLEND_COLOR_BURN = 7
BLEND_SOFT_LIGHT = 8
BLEND_HARD_LIGHT = 9
BLEND_DIFFERENCE = 10
BLEND_EXCLUSION = 11
BLEND_HUE = 12
BLEND_SATURATION = 13
BLEND_COLOR = 14
BLEND_LUMINOSITY = 15
BLEND_CLEAR = 16
BLEND_COPY = 17
BLEND_SOURCE_IN = 18
BLEND_SOURCE_OUT = 19
BLEND_SOURCE_ATOP = 20
BLEND_DESTINATION_OVER = 21
BLEND_DESTINATION_IN = 22
BLEND_DESTINATION_OUT = 23
BLEND_DESTINATION_ATOP = 24
BLEND_XOR = 25
BLEND_PLUS_DARKER = 26
BLEND_PLUS_LIGHTER = 27

# 线条样式常量 (Path)
LINE_CAP_BUTT = 0
LINE_CAP_ROUND = 1
LINE_CAP_SQUARE = 2
LINE_JOIN_MITER = 0
LINE_JOIN_ROUND = 1
LINE_JOIN_BEVEL = 2

# Image 渲染模式
RENDERING_MODE_AUTOMATIC = 0
RENDERING_MODE_ORIGINAL = 1
RENDERING_MODE_TEMPLATE = 2

# ContentMode常量
CONTENT_SCALE_TO_FILL = 0
CONTENT_SCALE_ASPECT_FIT = 1
CONTENT_SCALE_ASPECT_FILL = 2
CONTENT_REDRAW = 3
CONTENT_CENTER = 4
CONTENT_TOP = 5
CONTENT_BOTTOM = 6
CONTENT_LEFT = 7
CONTENT_RIGHT = 8
CONTENT_TOP_LEFT = 9
CONTENT_TOP_RIGHT = 10
CONTENT_BOTTOM_LEFT = 11
CONTENT_BOTTOM_RIGHT = 12

class Color:
    """颜色类，兼容Pythonista的ui.Color"""
    
    # 预定义颜色
    COLORS = {
        'black': (0, 0, 0, 1),
        'white': (1, 1, 1, 1),
        'red': (1, 0, 0, 1),
        'green': (0, 1, 0, 1),
        'blue': (0, 0, 1, 1),
        'yellow': (1, 1, 0, 1),
        'orange': (1, 0.5, 0, 1),
        'purple': (0.5, 0, 0.5, 1),
        'pink': (1, 0.75, 0.8, 1),
        'gray': (0.5, 0.5, 0.5, 1),
        'lightgray': (0.75, 0.75, 0.75, 1),
        'darkgray': (0.25, 0.25, 0.25, 1),
        'cyan': (0, 1, 1, 1),
        'magenta': (1, 0, 1, 1),
        'brown': (0.6, 0.4, 0.2, 1),
        'clear': (0, 0, 0, 0),
    }
    
    def __init__(self, r, g, b, a=1.0):
        self.r = r
        self.g = g
        self.b = b
        self.a = a
    
    @classmethod
    def rgb(cls, r, g, b, a=1.0):
        """创建RGB颜色 (0-1范围)"""
        return cls(r, g, b, a)
    
    @classmethod
    def hex(cls, hex_string):
        """从十六进制字符串创建颜色 (#RGB, #RRGGBB, #RRGGBBAA)"""
        try:
            hex_string = hex_string.lstrip('#')
            
            # 支持3字符短格式 (#FFF -> #FFFFFF)
            if len(hex_string) == 3:
                hex_string = ''.join([c*2 for c in hex_string])  # FFF -> FFFFFF
            
            # 支持4字符短格式 (#RGBA -> #RRGGBBAA)
            elif len(hex_string) == 4:
                hex_string = ''.join([c*2 for c in hex_string])  # RGBA -> RRGGBBAA
            
            # 标准6字符格式 (#RRGGBB)
            if len(hex_string) == 6:
                r = int(hex_string[0:2], 16) / 255.0
                g = int(hex_string[2:4], 16) / 255.0
                b = int(hex_string[4:6], 16) / 255.0
                return cls(r, g, b, 1.0)
            
            # 标准8字符格式 (#RRGGBBAA)
            elif len(hex_string) == 8:
                r = int(hex_string[0:2], 16) / 255.0
                g = int(hex_string[2:4], 16) / 255.0
                b = int(hex_string[4:6], 16) / 255.0
                a = int(hex_string[6:8], 16) / 255.0
                return cls(r, g, b, a)
            
            # 格式不正确
            print(f"⚠️ [Color.hex] 不支持的十六进制格式: '{hex_string}', 长度: {len(hex_string)}")
            return cls(0, 0, 0, 1)
            
        except (ValueError, IndexError) as e:
            print(f"❌ [Color.hex] 十六进制颜色解析失败: '{hex_string}', 错误: {e}")
            return cls(0, 0, 0, 1)
    
    @classmethod
    def named(cls, name):
        """从预定义颜色名称创建颜色，支持 iOS 语义色（如 systemBackground）"""
        lower = name.lower()
        rgba = cls.COLORS.get(lower)
        if rgba is not None:
            return cls(*rgba)
        semantic = _resolve_semantic_color(name)
        if semantic is not None:
            return cls(*semantic)
        return cls(0, 0, 0, 1)
    
    def __repr__(self):
        return f"Color(r={self.r}, g={self.g}, b={self.b}, a={self.a})"


class Point:
    """二维点，兼容 Pythonista 的 ui.Point"""
    def __init__(self, x=0.0, y=0.0):
        if isinstance(x, (tuple, list)) and len(x) >= 2:
            self.x, self.y = float(x[0]), float(x[1])
        else:
            self.x, self.y = float(x), float(y)
    
    def __getitem__(self, i):
        return (self.x, self.y)[i]
    
    def __len__(self):
        return 2
    
    def as_tuple(self):
        return (self.x, self.y)


class Size:
    """尺寸，兼容 Pythonista 的 ui.Size"""
    def __init__(self, w=0.0, h=0.0):
        if isinstance(w, (tuple, list)) and len(w) >= 2:
            self.w = self.width = float(w[0])
            self.h = self.height = float(w[1])
        else:
            self.w = self.width = float(w)
            self.h = self.height = float(h)
    
    def __getitem__(self, i):
        return (self.w, self.h)[i]
    
    def __len__(self):
        return 2


class Rect:
    """矩形，兼容 Pythonista 的 ui.Rect"""
    def __init__(self, x=0.0, y=0.0, w=0.0, h=0.0):
        if isinstance(x, (tuple, list)):
            arr = x
            if len(arr) >= 4:
                self.x, self.y = float(arr[0]), float(arr[1])
                self.w = self.width = float(arr[2])
                self.h = self.height = float(arr[3])
            else:
                self.x, self.y = 0.0, 0.0
                self.w = self.width = self.h = self.height = 0.0
        else:
            self.x, self.y = float(x), float(y)
            self.w = self.width = float(w)
            self.h = self.height = float(h)
    
    @property
    def min_x(self): return self.x
    @property
    def min_y(self): return self.y
    @property
    def max_x(self): return self.x + self.w
    @property
    def max_y(self): return self.y + self.h
    @property
    def origin(self): return Point(self.x, self.y)
    @property
    def size(self): return Size(self.w, self.h)
    
    def center(self):
        return Point(self.x + self.w / 2, self.y + self.h / 2)
    
    def as_tuple(self):
        return (self.x, self.y, self.w, self.h)
    
    def contains_point(self, point):
        px, py = point[0], point[1] if len(point) > 1 else point[0]
        return self.x <= px <= self.max_x and self.y <= py <= self.max_y
    
    def contains_rect(self, rect):
        r = rect if hasattr(rect, 'as_tuple') else Rect(*rect)
        return (self.contains_point((r.x, r.y)) and 
                self.contains_point((r.max_x, r.max_y)))
    
    def inset(self, dx, dy):
        return Rect(self.x + dx, self.y + dy, self.w - 2*dx, self.h - 2*dy)
    
    def intersection(self, rect):
        r = rect if hasattr(rect, 'as_tuple') else Rect(*rect)
        x1 = max(self.x, r.x)
        y1 = max(self.y, r.y)
        x2 = min(self.max_x, r.max_x)
        y2 = min(self.max_y, r.max_y)
        if x1 >= x2 or y1 >= y2:
            return Rect(0, 0, 0, 0)
        return Rect(x1, y1, x2 - x1, y2 - y1)
    
    def intersects(self, rect):
        return self.intersection(rect).w > 0 and self.intersection(rect).h > 0
    
    def translate(self, dx, dy):
        return Rect(self.x + dx, self.y + dy, self.w, self.h)
    
    def union(self, rect):
        r = rect if hasattr(rect, 'as_tuple') else Rect(*rect)
        x1 = min(self.x, r.x)
        y1 = min(self.y, r.y)
        x2 = max(self.max_x, r.max_x)
        y2 = max(self.max_y, r.max_y)
        return Rect(x1, y1, x2 - x1, y2 - y1)
    
    def __getitem__(self, i):
        return (self.x, self.y, self.w, self.h)[i]
    
    def __len__(self):
        return 4


class Transform:
    """2D 仿射变换，兼容 Pythonista 的 ui.Transform"""
    def __init__(self, a=1.0, b=0.0, c=0.0, d=1.0, tx=0.0, ty=0.0):
        self.a, self.b, self.c, self.d = a, b, c, d
        self.tx, self.ty = tx, ty
    
    @classmethod
    def rotation(cls, rad):
        import math
        c, s = math.cos(rad), math.sin(rad)
        return cls(c, s, -s, c, 0, 0)
    
    @classmethod
    def scale(cls, sx, sy):
        return cls(sx, 0, 0, sy, 0, 0)
    
    @classmethod
    def translation(cls, tx, ty):
        return cls(1, 0, 0, 1, tx, ty)
    
    def concat(self, other):
        return Transform(
            self.a * other.a + self.c * other.b,
            self.b * other.a + self.d * other.b,
            self.a * other.c + self.c * other.d,
            self.b * other.c + self.d * other.d,
            self.a * other.tx + self.c * other.ty + self.tx,
            self.b * other.tx + self.d * other.ty + self.ty
        )
    
    def invert(self):
        det = self.a * self.d - self.b * self.c
        if abs(det) < 1e-10:
            return Transform()
        return Transform(
            self.d / det, -self.b / det, -self.c / det, self.a / det,
            (self.c * self.ty - self.d * self.tx) / det,
            (self.b * self.tx - self.a * self.ty) / det
        )


class Touch:
    """触摸事件，兼容 Pythonista 的 ui.Touch（简化实现）"""
    def __init__(self, location=(0, 0), prev_location=None, phase='began', touch_id=0, timestamp=0):
        self.location = Point(location[0], location[1]) if len(location) >= 2 else Point(0, 0)
        self.prev_location = Point(prev_location[0], prev_location[1]) if prev_location and len(prev_location) >= 2 else self.location
        self.phase = phase  # 'began','moved','ended','stationary','cancelled'
        self.touch_id = touch_id
        self.timestamp = timestamp


class GestureSender:
    """手势识别器回调的 sender 对象，兼容 Pythonista（state, location, translation, scale, direction）"""
    STATE_POSSIBLE = 0
    STATE_BEGAN = 1
    STATE_CHANGED = 2
    STATE_ENDED = 3
    STATE_CANCELLED = 4
    DIRECTION_LEFT = 1
    DIRECTION_RIGHT = 2
    DIRECTION_UP = 3
    DIRECTION_DOWN = 4

    def __init__(self, view=None, state=0, location=(0, 0), translation=(0, 0), scale=1.0, direction=0):
        self.view = view
        self.state = state
        self.location = Point(location[0], location[1]) if len(location) >= 2 else Point(0, 0)
        self.translation = (float(translation[0]), float(translation[1])) if len(translation) >= 2 else (0.0, 0.0)
        self.scale = float(scale)
        self.direction = direction


class GestureRecognizer:
    """手势识别器基类，兼容 Pythonista（action(sender)）"""
    def __init__(self, gesture_id: str):
        self._gesture_id = gesture_id
        self._callback_id = None
        self._action = None

    def _invoke_action(self, sender: GestureSender) -> None:
        if self._action and callable(self._action):
            self._action(sender)

    @property
    def action(self):
        return self._action

    @action.setter
    def action(self, value):
        self._action = value


class TapGestureRecognizer(GestureRecognizer):
    """点击手势（Pythonista 兼容）"""
    def __init__(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_create_tap_gesture_recognizer'):
            raise RuntimeError('ui: 手势识别器不可用')
        ptr = lib.ui_create_tap_gesture_recognizer()
        if not ptr:
            raise RuntimeError('ui: 创建 TapGestureRecognizer 失败')
        gid = ctypes.string_at(ptr).decode('utf-8')
        lib.ui_free_string(ptr)
        super().__init__(gid)

    @property
    def number_of_taps_required(self) -> int:
        return getattr(self, '_num_taps', 1)

    @number_of_taps_required.setter
    def number_of_taps_required(self, value: int):
        self._num_taps = max(1, int(value))
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_gesture_set_tap_number_of_taps_required'):
            lib.ui_gesture_set_tap_number_of_taps_required(self._gesture_id.encode('utf-8'), self._num_taps)

    @property
    def number_of_touches_required(self) -> int:
        return getattr(self, '_num_touches', 1)

    @number_of_touches_required.setter
    def number_of_touches_required(self, value: int):
        self._num_touches = max(1, int(value))
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_gesture_set_tap_number_of_touches_required'):
            lib.ui_gesture_set_tap_number_of_touches_required(self._gesture_id.encode('utf-8'), self._num_touches)


class PanGestureRecognizer(GestureRecognizer):
    """拖动手势（Pythonista 兼容）"""
    def __init__(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_create_pan_gesture_recognizer'):
            raise RuntimeError('ui: 手势识别器不可用')
        ptr = lib.ui_create_pan_gesture_recognizer()
        if not ptr:
            raise RuntimeError('ui: 创建 PanGestureRecognizer 失败')
        gid = ctypes.string_at(ptr).decode('utf-8')
        lib.ui_free_string(ptr)
        super().__init__(gid)


class PinchGestureRecognizer(GestureRecognizer):
    """捏合手势（Pythonista 兼容）"""
    def __init__(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_create_pinch_gesture_recognizer'):
            raise RuntimeError('ui: 手势识别器不可用')
        ptr = lib.ui_create_pinch_gesture_recognizer()
        if not ptr:
            raise RuntimeError('ui: 创建 PinchGestureRecognizer 失败')
        gid = ctypes.string_at(ptr).decode('utf-8')
        lib.ui_free_string(ptr)
        super().__init__(gid)


class SwipeGestureRecognizer(GestureRecognizer):
    """滑动手势（Pythonista 兼容），direction: LEFT=1, RIGHT=2, UP=3, DOWN=4"""
    def __init__(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_create_swipe_gesture_recognizer'):
            raise RuntimeError('ui: 手势识别器不可用')
        ptr = lib.ui_create_swipe_gesture_recognizer()
        if not ptr:
            raise RuntimeError('ui: 创建 SwipeGestureRecognizer 失败')
        gid = ctypes.string_at(ptr).decode('utf-8')
        lib.ui_free_string(ptr)
        super().__init__(gid)

    @property
    def direction(self) -> int:
        return getattr(self, '_direction', 2)  # 2=RIGHT

    @direction.setter
    def direction(self, value: int):
        self._direction = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_gesture_set_swipe_direction'):
            lib.ui_gesture_set_swipe_direction(self._gesture_id.encode('utf-8'), self._direction)


class LongPressGestureRecognizer(GestureRecognizer):
    """长按手势（Pythonista 兼容）"""
    def __init__(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_create_long_press_gesture_recognizer'):
            raise RuntimeError('ui: 手势识别器不可用')
        ptr = lib.ui_create_long_press_gesture_recognizer()
        if not ptr:
            raise RuntimeError('ui: 创建 LongPressGestureRecognizer 失败')
        gid = ctypes.string_at(ptr).decode('utf-8')
        lib.ui_free_string(ptr)
        super().__init__(gid)

    @property
    def minimum_press_duration(self) -> float:
        return getattr(self, '_min_duration', 0.5)

    @minimum_press_duration.setter
    def minimum_press_duration(self, value: float):
        self._min_duration = float(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_gesture_set_long_press_minimum_press_duration'):
            lib.ui_gesture_set_long_press_minimum_press_duration(self._gesture_id.encode('utf-8'), self._min_duration)


def _image_to_bytes(value) -> Optional[bytes]:
    """将 Image/路径/PIL/bytes 转为 PNG 字节"""
    if value is None:
        return None
    if hasattr(value, '_data') and isinstance(getattr(value, '_data', None), bytes):
        return value._data
    if hasattr(value, 'save'):  # PIL
        buf = BytesIO()
        value.save(buf, format='PNG')
        return buf.getvalue()
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        try:
            with open(value, 'rb') as f:
                return f.read()
        except Exception:
            pass
    return None


def _flex_to_autoresizing_mask(flex: str) -> int:
    """将 Pythonista flex 字符串转换为 UIView.autoresizingMask 位掩码"""
    if not flex:
        return 0
    mask = 0
    # UIViewAutoresizing: L=1<<0, W=1<<1, R=1<<2, T=1<<3, H=1<<4, B=1<<5
    m = {'L': 1, 'W': 2, 'R': 4, 'T': 8, 'H': 16, 'B': 32,
         'l': 1, 'w': 2, 'r': 4, 't': 8, 'h': 16, 'b': 32}
    for c in flex:
        mask |= m.get(c, 0)
    return mask


_SEMANTIC_COLOR_NAMES = frozenset({
    'label', 'secondarylabel', 'secondary_label',
    'tertiarylabel', 'tertiary_label',
    'quaternarylabel', 'quaternary_label',
    'systembackground', 'system_background', 'background',
    'secondarysystembackground', 'secondary_system_background',
    'tertiarysystembackground', 'tertiary_system_background',
    'systemgroupedbackground', 'system_grouped_background',
    'secondarysystemgroupedbackground', 'secondary_system_grouped_background',
    'tertiarysystemgroupedbackground', 'tertiary_system_grouped_background',
    'separator', 'opaqueseparator', 'opaque_separator',
    'link', 'placeholdertext', 'placeholder_text',
    'systemfill', 'system_fill',
    'secondarysystemfill', 'secondary_system_fill',
    'tertiarysystemfill', 'tertiary_system_fill',
    'quaternarysystemfill', 'quaternary_system_fill',
    'systemred', 'system_red', 'systemblue', 'system_blue',
    'systemgreen', 'system_green', 'systemorange', 'system_orange',
    'systemyellow', 'system_yellow', 'systempink', 'system_pink',
    'systempurple', 'system_purple', 'systemteal', 'system_teal',
    'systemindigo', 'system_indigo', 'systembrown', 'system_brown',
    'systemcyan', 'system_cyan', 'systemmint', 'system_mint',
    'systemgray', 'system_gray',
    'systemgray2', 'system_gray2', 'systemgray3', 'system_gray3',
    'systemgray4', 'system_gray4', 'systemgray5', 'system_gray5',
    'systemgray6', 'system_gray6',
    'darktext', 'dark_text', 'lighttext', 'light_text',
})


def _resolve_semantic_color(name: str):
    """通过 Swift 桥接解析 iOS 语义色，返回 (r, g, b, a) 或 None"""
    lib = _init_lib()
    if not lib or not hasattr(lib, 'ui_resolve_semantic_color') or not lib.ui_resolve_semantic_color:
        return None
    out = (ctypes.c_double * 4)()
    lib.ui_resolve_semantic_color(name.encode('utf-8'), out)
    if out[0] < 0:
        return None
    return (float(out[0]), float(out[1]), float(out[2]), float(out[3]))


def parse_color(color) -> Tuple[float, float, float, float]:
    """解析颜色参数为RGBA元组，支持语义色（systemBackground 等）自适应深色/浅色模式"""
    if color is None:
        return (0, 0, 0, 0)
    elif isinstance(color, Color):
        return (color.r, color.g, color.b, color.a)
    elif isinstance(color, str):
        if color.lower() == 'none':
            return (0, 0, 0, 0)
        
        color_stripped = color.strip()
        if color_stripped.startswith('#'):
            try:
                hex_color = Color.hex(color_stripped)
                return (hex_color.r, hex_color.g, hex_color.b, hex_color.a)
            except (ValueError, IndexError) as e:
                print(f"⚠️ [parse_color] 十六进制颜色解析失败: '{color_stripped}', 错误: {e}")
                return (0, 0, 0, 1)
        
        if color_stripped.lower() in _SEMANTIC_COLOR_NAMES:
            resolved = _resolve_semantic_color(color_stripped)
            if resolved is not None:
                return resolved
        
        try:
            named_color = Color.named(color)
            return (named_color.r, named_color.g, named_color.b, named_color.a)
        except Exception:
            semantic = _resolve_semantic_color(color_stripped)
            if semantic is not None:
                return semantic
            print(f"⚠️ [parse_color] 颜色名称未找到: '{color}', 返回黑色")
            return (0, 0, 0, 1)
    elif isinstance(color, (tuple, list)):
        if len(color) == 3:
            return (color[0], color[1], color[2], 1.0)
        elif len(color) == 4:
            return tuple(color)
    return (0, 0, 0, 1)


class Font:
    """字体类，兼容Pythonista的ui.Font"""
    
    def __init__(self, name='System', size=17):
        self.name = name
        self.size = size
    
    @classmethod
    def system_font_of_size(cls, size):
        """系统字体"""
        return cls('System', size)
    
    @classmethod
    def bold_system_font_of_size(cls, size):
        """粗体系统字体"""
        return cls('System-Bold', size)
    
    @classmethod
    def italic_system_font_of_size(cls, size):
        """斜体系统字体"""
        return cls('System-Italic', size)
    
    def __repr__(self):
        return f"Font(name='{self.name}', size={self.size})"


def parse_font(font) -> Tuple[str, float]:
    """解析字体参数为(name, size)元组"""
    if isinstance(font, Font):
        return (font.name, font.size)
    elif isinstance(font, str):
        return (font, 17)
    elif isinstance(font, (tuple, list)) and len(font) >= 2:
        return (font[0], font[1])
    return ('System', 17)


# ==================== View基类 ====================

class View:
    """
    视图基类，所有UI组件的父类
    
    兼容Pythonista的ui.View API
    """
    
    def __init__(self, frame=None, **kwargs):
        view_id = kwargs.pop('view_id', None)
        self._owns_view = True
        if view_id is not None:
            self._view_id = view_id
            self._owns_view = False
        else:
            lib = _init_lib()
            if not lib:
                raise RuntimeError("无法初始化UI库")
            view_id_ptr = lib.ui_create_view()
            if not view_id_ptr:
                raise RuntimeError("创建视图失败")
            self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
            lib.ui_free_string(view_id_ptr)
            _register_view(self._view_id, self)
        
        # 子视图列表
        self._subviews = []
        self._superview = None
        
        # flex, name (Pythonista 兼容)
        self._flex = ''
        self._name = ''
        
        # 回调函数
        self._callbacks = {}
        
        # 设置frame
        if frame:
            self.frame = frame
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    def __del__(self):
        """析构函数，清理Swift端视图"""
        try:
            if hasattr(self, '_view_id'):
                _unregister_view(self._view_id)
            if getattr(self, '_owns_view', True) and hasattr(self, '_view_id'):
                lib = _init_lib()
                if lib:
                    lib.ui_destroy_view(self._view_id.encode('utf-8'))
        except Exception:
            pass
    
    # ==================== 属性 ====================
    
    @property
    def frame(self) -> Tuple[float, float, float, float]:
        """获取frame (x, y, width, height)"""
        lib = _init_lib()
        if not lib:
            return (0, 0, 0, 0)
        
        frame_array = (ctypes.c_double * 4)()
        lib.ui_get_frame(self._view_id.encode('utf-8'), frame_array)
        return tuple(frame_array)
    
    @frame.setter
    def frame(self, value: Tuple[float, float, float, float]):
        """设置frame (x, y, width, height)"""
        lib = _init_lib()
        if not lib:
            return
        
        x, y, w, h = value
        lib.ui_set_frame(self._view_id.encode('utf-8'), x, y, w, h)
    
    @property
    def x(self) -> float:
        return self.frame[0]
    
    @x.setter
    def x(self, value: float):
        x, y, w, h = self.frame
        self.frame = (value, y, w, h)
    
    @property
    def y(self) -> float:
        return self.frame[1]
    
    @y.setter
    def y(self, value: float):
        x, y, w, h = self.frame
        self.frame = (x, value, w, h)
    
    @property
    def width(self) -> float:
        return self.frame[2]
    
    @width.setter
    def width(self, value: float):
        x, y, w, h = self.frame
        self.frame = (x, y, value, h)
    
    @property
    def height(self) -> float:
        return self.frame[3]
    
    @height.setter
    def height(self, value: float):
        x, y, w, h = self.frame
        self.frame = (x, y, w, value)
    
    @property
    def background_color(self):
        """背景颜色"""
        return self._background_color if hasattr(self, '_background_color') else None
    
    @background_color.setter
    def background_color(self, value):
        """设置背景颜色"""
        lib = _init_lib()
        if not lib:
            return
        
        self._background_color = value
        
        # ✅ 如果是None，设置为透明色（不显示背景）
        if value is None:
            r, g, b, a = (0, 0, 0, 0)  # 完全透明
        else:
            r, g, b, a = parse_color(value)
        lib.ui_set_background_color(self._view_id.encode('utf-8'), r, g, b, a)
    
    @property
    def alpha(self) -> float:
        """透明度 (0.0-1.0)"""
        lib = _init_lib()
        if lib and hasattr(self, '_view_id') and self._view_id:
            return float(lib.ui_get_alpha(self._view_id.encode('utf-8')))
        return self._alpha if hasattr(self, '_alpha') else 1.0
    
    @alpha.setter
    def alpha(self, value: float):
        lib = _init_lib()
        if not lib:
            return
        
        self._alpha = value
        lib.ui_set_alpha(self._view_id.encode('utf-8'), value)
    
    @property
    def hidden(self) -> bool:
        lib = _init_lib()
        if lib and hasattr(self, '_view_id') and self._view_id:
            return bool(lib.ui_get_hidden(self._view_id.encode('utf-8')))
        return self._hidden if hasattr(self, '_hidden') else False
    
    @hidden.setter
    def hidden(self, value: bool):
        lib = _init_lib()
        if not lib:
            return
        
        self._hidden = value
        lib.ui_set_hidden(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def center(self):
        """View center as ``Point(x, y)``."""
        lib = _init_lib()
        if lib and hasattr(self, '_view_id') and self._view_id:
            out = (ctypes.c_double * 2)()
            lib.ui_get_center(self._view_id.encode('utf-8'), out)
            return Point(out[0], out[1])
        f = self.frame
        return Point(f[0] + f[2] / 2.0, f[1] + f[3] / 2.0)

    @center.setter
    def center(self, value):
        lib = _init_lib()
        if not lib:
            return
        x, y = value if not isinstance(value, Point) else (value.x, value.y)
        lib.ui_set_center(self._view_id.encode('utf-8'), float(x), float(y))
    
    @property
    def corner_radius(self) -> float:
        """圆角半径"""
        return self._corner_radius if hasattr(self, '_corner_radius') else 0
    
    @corner_radius.setter
    def corner_radius(self, value: float):
        """设置圆角半径"""
        lib = _init_lib()
        if not lib:
            return
        
        self._corner_radius = value
        lib.ui_set_corner_radius(self._view_id.encode('utf-8'), value)
    
    @property
    def border_width(self) -> float:
        """边框宽度"""
        return self._border_width if hasattr(self, '_border_width') else 0
    
    @border_width.setter
    def border_width(self, value: float):
        """设置边框宽度"""
        lib = _init_lib()
        if not lib:
            return
        
        self._border_width = value
        lib.ui_set_border_width(self._view_id.encode('utf-8'), value)
    
    @property
    def title(self) -> str:
        """展示时的导航栏标题（present 时显示）"""
        return getattr(self, '_title', '') or ''

    @title.setter
    def title(self, value: str):
        self._title = value or ''

    @property
    def content_mode(self) -> int:
        return getattr(self, '_content_mode', CONTENT_SCALE_TO_FILL)
    
    @content_mode.setter
    def content_mode(self, value: int):
        lib = _init_lib()
        if lib:
            self._content_mode = value
            lib.ui_set_content_mode(self._view_id.encode('utf-8'), value)
    
    @property
    def touch_enabled(self) -> bool:
        return getattr(self, '_touch_enabled', True)
    
    @touch_enabled.setter
    def touch_enabled(self, value: bool):
        lib = _init_lib()
        if lib:
            self._touch_enabled = bool(value)
            lib.ui_set_user_interaction_enabled(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def multitouch_enabled(self) -> bool:
        return getattr(self, '_multitouch_enabled', False)
    
    @multitouch_enabled.setter
    def multitouch_enabled(self, value: bool):
        lib = _init_lib()
        if lib:
            self._multitouch_enabled = bool(value)
            lib.ui_set_multiple_touch_enabled(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def transform(self):
        return getattr(self, '_transform', None)
    
    @transform.setter
    def transform(self, value):
        lib = _init_lib()
        if not lib:
            return
        self._transform = value
        if value is None:
            lib.ui_set_transform(self._view_id.encode('utf-8'), 1, 0, 0, 1, 0, 0)
        elif isinstance(value, Transform):
            lib.ui_set_transform(self._view_id.encode('utf-8'),
                                 value.a, value.b, value.c, value.d, value.tx, value.ty)
    
    @property
    def bg_color(self):
        return self.background_color
    
    @bg_color.setter
    def bg_color(self, value):
        self.background_color = value
    
    @property
    def tint_color(self):
        """tint_color（Pythonista 兼容）- 用于 draw 等，默认系统蓝"""
        return getattr(self, '_tint_color', (0, 0.478, 1, 1))
    
    @tint_color.setter
    def tint_color(self, value):
        c = parse_color(value) if value is not None else (0, 0.478, 1, 1)
        self._tint_color = c
        lib = _init_lib()
        if lib and hasattr(self, '_view_id') and self._view_id:
            lib.ui_set_tint_color(self._view_id.encode('utf-8'), c[0], c[1], c[2], c[3] if len(c) > 3 else 1.0)
    
    @property
    def left_button_items(self):
        return tuple(getattr(self, '_left_button_items', []) or [])
    
    @left_button_items.setter
    def left_button_items(self, value):
        self._left_button_items = list(value) if value else []
    
    @property
    def right_button_items(self):
        return tuple(getattr(self, '_right_button_items', []) or [])
    
    @right_button_items.setter
    def right_button_items(self, value):
        self._right_button_items = list(value) if value else []
    
    def __getitem__(self, name: str):
        """按 name 查找子视图"""
        for sv in self._subviews:
            if getattr(sv, 'name', None) == name:
                return sv
        raise KeyError(name)
    
    @property
    def border_color(self):
        """边框颜色"""
        return self._border_color if hasattr(self, '_border_color') else None

    @border_color.setter
    def border_color(self, value):
        """设置边框颜色"""
        lib = _init_lib()
        if not lib:
            return
        
        self._border_color = value
        r, g, b, a = parse_color(value)
        lib.ui_set_border_color(self._view_id.encode('utf-8'), r, g, b, a)
    
    @property
    def flex(self) -> str:
        """Flex 布局字符串（Pythonista 兼容）"""
        return getattr(self, '_flex', '')
    
    @flex.setter
    def flex(self, value: str):
        self._flex = value or ''
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_autoresizing_mask'):
            mask = _flex_to_autoresizing_mask(self._flex)
            lib.ui_set_autoresizing_mask(self._view_id.encode('utf-8'), mask)
    
    @property
    def name(self) -> str:
        """视图名称，用于 load_view 绑定"""
        return getattr(self, '_name', '')
    
    @name.setter
    def name(self, value: str):
        self._name = value or ''
    
    @property
    def subviews(self) -> tuple:
        """子视图元组（只读）"""
        return tuple(self._subviews)
    
    @property
    def superview(self):
        """父视图"""
        return getattr(self, '_superview', None)
    
    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        """边界 (0, 0, width, height)"""
        x, y, w, h = self.frame
        return (0, 0, w, h)
    
    @bounds.setter
    def bounds(self, value):
        x, y, _, _ = self.frame
        v = value if isinstance(value, (tuple, list)) else (0, 0, 0, 0)
        w = v[2] if len(v) > 2 else self.frame[2]
        h = v[3] if len(v) > 3 else self.frame[3]
        self.frame = (x, y, w, h)
    
    @property
    def center(self) -> Tuple[float, float]:
        """中心点"""
        x, y, w, h = self.frame
        return (x + w / 2, y + h / 2)
    
    @center.setter
    def center(self, value):
        x, y, w, h = self.frame
        cx, cy = value[0], value[1]
        self.frame = (cx - w / 2, cy - h / 2, w, h)
    
    # ==================== 视图层次方法 ====================
    
    def add_subview(self, subview):
        """添加子视图"""
        lib = _init_lib()
        if not lib:
            return
        lib.ui_add_subview(self._view_id.encode('utf-8'), subview._view_id.encode('utf-8'))
        if subview in self._subviews:
            return
        self._subviews.append(subview)
        subview._superview = self
    
    def remove_subview(self, subview):
        """从自身移除指定子视图"""
        if subview in self._subviews:
            lib = _init_lib()
            if lib:
                lib.ui_remove_from_superview(subview._view_id.encode('utf-8'))
            self._subviews.remove(subview)
            subview._superview = None
    
    def remove_from_superview(self):
        """从父视图移除"""
        lib = _init_lib()
        if not lib:
            return
        lib.ui_remove_from_superview(self._view_id.encode('utf-8'))
        parent = getattr(self, '_superview', None)
        if parent and self in parent._subviews:
            parent._subviews.remove(self)
        self._superview = None
    
    def set_needs_display(self):
        """标记需要重绘"""
        lib = _init_lib()
        if lib:
            lib.ui_set_needs_display(self._view_id.encode('utf-8'))
    
    def bring_to_front(self):
        """置于最前"""
        lib = _init_lib()
        if lib:
            lib.ui_bring_to_front(self._view_id.encode('utf-8'))
    
    def send_to_back(self):
        """置于最后"""
        lib = _init_lib()
        if lib:
            lib.ui_send_to_back(self._view_id.encode('utf-8'))

    def bring_subview_to_front(self, subview: 'View') -> None:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_bring_subview_to_front'):
            lib.ui_bring_subview_to_front(self._view_id.encode('utf-8'), subview._view_id.encode('utf-8'))

    def send_subview_to_back(self, subview: 'View') -> None:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_send_subview_to_back'):
            lib.ui_send_subview_to_back(self._view_id.encode('utf-8'), subview._view_id.encode('utf-8'))

    def size_to_fit(self) -> None:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_size_to_fit'):
            lib.ui_size_to_fit(self._view_id.encode('utf-8'))

    def layout(self) -> None:
        """Override in subclass. Called when the view's frame changes."""
        pass

    def draw(self) -> None:
        """Override in subclass for custom drawing."""
        pass

    def keyboard_frame_did_change(self, frame) -> None:
        """Override in subclass. Called when the keyboard frame changes."""
        pass

    def set_needs_layout(self) -> None:
        self.set_needs_display()

    def update_layout(self) -> None:
        self.set_needs_display()

    @property
    def clips_to_bounds(self) -> bool:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_clips_to_bounds'):
            return lib.ui_get_clips_to_bounds(self._view_id.encode('utf-8')) != 0
        return False

    @clips_to_bounds.setter
    def clips_to_bounds(self, value: bool) -> None:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_clips_to_bounds'):
            lib.ui_set_clips_to_bounds(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def accessibility_label(self):
        return getattr(self, '_accessibility_label', None)

    @accessibility_label.setter
    def accessibility_label(self, value):
        self._accessibility_label = value

    @property
    def accessibility_value(self):
        return getattr(self, '_accessibility_value', None)

    @accessibility_value.setter
    def accessibility_value(self, value):
        self._accessibility_value = value

    @property
    def accessibility_hint(self):
        return getattr(self, '_accessibility_hint', None)

    @accessibility_hint.setter
    def accessibility_hint(self, value):
        self._accessibility_hint = value

    def point_from_window(self, point):
        return convert_point(point, None, self)

    def point_to_window(self, point):
        return convert_point(point, self, None)

    def add_gesture_recognizer(self, gesture_recognizer: 'GestureRecognizer') -> None:
        """添加手势识别器（Pythonista 兼容）"""
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_gesture_add_to_view'):
            return
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = (lambda gr: lambda sender: gr._invoke_action(sender))(gesture_recognizer)
        gesture_recognizer._callback_id = callback_id
        lib.ui_gesture_add_to_view(
            gesture_recognizer._gesture_id.encode('utf-8'),
            self._view_id.encode('utf-8'),
            callback_id.encode('utf-8'),
        )
    
    # ==================== 展示方法 ====================
    
    def present(self, style='fullscreen', animated=True, hide_title_bar=False, **kwargs):
        """
        展示视图
        
        参数:
            style (str): 'fullscreen'/'full_screen'(全屏), 'sheet'(半屏), 'popover'(弹窗)
            animated (bool): 是否使用过渡动画，默认 True
            hide_title_bar (bool): 是否隐藏标题栏，默认 False
        """
        # Pythonista 兼容：'full_screen' 与 'fullscreen' 等价
        style = style.replace('_', '') if isinstance(style, str) and 'full' in style.lower() else style
        lib = _init_lib()
        if not lib:
            return
        
        # 注册关闭回调（支持 wait_modal）
        import threading
        if not hasattr(self, '_modal_event'):
            self._modal_event = threading.Event()
        self._modal_event.clear()
        
        user_close = kwargs.get('close_action')
        def _close_wrapper():
            self._modal_event.set()
            if user_close:
                try:
                    user_close()
                except Exception:
                    pass
        close_callback_id = str(uuid.uuid4())
        _callbacks[close_callback_id] = _close_wrapper
        self._register_callback('close', close_callback_id)
        
        view_id_bytes = self._view_id.encode('utf-8')
        style_bytes = style.encode('utf-8')
        t = getattr(self, '_title', None)
        if t:
            lib.ui_set_presentation_title(view_id_bytes, t.encode('utf-8'))
        if hasattr(lib, 'ui_set_present_options') and lib.ui_set_present_options:
            lib.ui_set_present_options(view_id_bytes, 1 if hide_title_bar else 0, 1 if animated else 0)
        callback_ptr = None
        if close_callback_id:
            callback_ptr = ctypes.c_char_p(close_callback_id.encode('utf-8'))
        lib.ui_present_view(view_id_bytes, style_bytes, callback_ptr)
    
    def close(self):
        """关闭视图"""
        lib = _init_lib()
        if lib:
            lib.ui_dismiss_view(self._view_id.encode('utf-8'), 1)
        event = getattr(self, '_modal_event', None)
        if event:
            event.set()
    
    def wait_modal(self):
        """阻塞直到视图被关闭（需在 present 之后调用）"""
        import threading
        if not hasattr(self, '_modal_event'):
            self._modal_event = threading.Event()
        self._modal_event.clear()
        self._modal_event.wait()
    
    # ==================== 回调管理 ====================
    
    def _register_callback(self, event, callback_id):
        """注册回调到Swift端"""
        lib = _init_lib()
        if not lib:
            return
        
        lib.ui_register_callback(
            self._view_id.encode('utf-8'),
            event.encode('utf-8'),
            callback_id.encode('utf-8')
        )


# ==================== ButtonItem ====================

class ButtonItem:
    """导航栏按钮项，用于 left_button_items / right_button_items"""
    def __init__(self, title='', image=None, action=None, **kwargs):
        self.title = title or ''
        self.image = image
        self.action = action
        self.enabled = kwargs.get('enabled', True)
        self.tint_color = kwargs.get('tint_color', None)


# ==================== Button ====================

class Button(View):
    """
    按钮组件
    
    示例:
        btn = ui.Button()
        btn.frame = (100, 100, 200, 50)
        btn.title = "点击我"
        btn.action = lambda sender: print("clicked")
    """
    
    def __init__(self, frame=None, title='', **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        
        # 创建Swift端按钮
        view_id_ptr = lib.ui_create_button()
        if not view_id_ptr:
            raise RuntimeError("创建按钮失败")
        
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        
        self._subviews = []
        self._callbacks = {}
        
        # 设置frame
        if frame:
            self.frame = frame
        
        # ✅ 支持在__init__中设置title
        if title:
            self.title = title
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def title(self) -> str:
        """按钮标题"""
        lib = _init_lib()
        if not lib:
            return ""
        
        title_ptr = lib.ui_get_button_title(self._view_id.encode('utf-8'))
        if not title_ptr:
            return ""
        
        title = ctypes.string_at(title_ptr).decode('utf-8')
        lib.ui_free_string(title_ptr)
        return title
    
    @title.setter
    def title(self, value: str):
        """设置按钮标题"""
        lib = _init_lib()
        if not lib:
            return
        
        lib.ui_set_button_title(self._view_id.encode('utf-8'), value.encode('utf-8'))
    
    @property
    def title_color(self):
        """按钮标题颜色"""
        return self._title_color if hasattr(self, '_title_color') else 'white'
    
    @title_color.setter
    def title_color(self, value):
        """设置按钮标题颜色"""
        lib = _init_lib()
        if not lib:
            return
        
        self._title_color = value
        r, g, b, a = parse_color(value)
        lib.ui_set_button_title_color(self._view_id.encode('utf-8'), r, g, b, a)
    
    @property
    def tint_color(self):
        """tint_color（Pythonista兼容）- 映射到title_color"""
        return self.title_color
    
    @tint_color.setter
    def tint_color(self, value):
        """设置tint_color（Pythonista兼容）- 实际设置title_color"""
        self.title_color = value
    
    @property
    def enabled(self):
        """按钮是否可用"""
        return self._enabled if hasattr(self, '_enabled') else True
    
    @enabled.setter
    def enabled(self, value: bool):
        lib = _init_lib()
        if lib:
            self._enabled = value
            lib.ui_set_button_enabled(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def image(self):
        return getattr(self, '_image', None)
    
    @image.setter
    def image(self, value):
        lib = _init_lib()
        if not lib:
            return
        self._image = value
        data = _image_to_bytes(value)
        if data:
            buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
            lib.ui_set_button_image(self._view_id.encode('utf-8'), ctypes.cast(buf, ctypes.c_void_p), len(data))
        else:
            lib.ui_set_button_image(self._view_id.encode('utf-8'), None, 0)
    
    @property
    def background_image(self):
        return getattr(self, '_background_image', None)
    
    @background_image.setter
    def background_image(self, value):
        lib = _init_lib()
        if not lib:
            return
        self._background_image = value
        data = _image_to_bytes(value)
        if data:
            buf = (ctypes.c_uint8 * len(data)).from_buffer_copy(data)
            lib.ui_set_button_background_image(self._view_id.encode('utf-8'), ctypes.cast(buf, ctypes.c_void_p), len(data))
        else:
            lib.ui_set_button_background_image(self._view_id.encode('utf-8'), None, 0)
    
    @property
    def action(self):
        """点击回调函数"""
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        """设置点击回调"""
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)

    @property
    def font(self):
        return getattr(self, '_font', ('System', 17))

    @font.setter
    def font(self, value):
        name, size = parse_font(value)
        self._font = (name, size)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_button_font'):
            lib.ui_set_button_font(self._view_id.encode('utf-8'), name.encode('utf-8'), float(size))


# ==================== Label ====================

class Label(View):
    """
    文本标签组件
    
    示例:
        label = ui.Label()
        label.frame = (10, 10, 200, 30)
        label.text = "Hello, World!"
        label.text_color = 'blue'
    """
    
    def __init__(self, frame=None, text='', **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        
        view_id_ptr = lib.ui_create_label()
        if not view_id_ptr:
            raise RuntimeError("创建标签失败")
        
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        
        self._subviews = []
        self._callbacks = {}
        
        # 设置frame
        if frame:
            self.frame = frame

        # number_of_lines=0 让长文本自动换行，避免被截断（可被 kwargs 覆盖）
        self._number_of_lines = 0
        lib.ui_set_label_number_of_lines(self._view_id.encode('utf-8'), 0)
        
        # ✅ 支持在__init__中设置text
        if text:
            self.text = text
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def text(self) -> str:
        """文本内容"""
        lib = _init_lib()
        if not lib:
            return ""
        
        text_ptr = lib.ui_get_label_text(self._view_id.encode('utf-8'))
        if not text_ptr:
            return ""
        
        text = ctypes.string_at(text_ptr).decode('utf-8')
        lib.ui_free_string(text_ptr)
        return text
    
    @text.setter
    def text(self, value: str):
        """设置文本"""
        lib = _init_lib()
        if lib:
            lib.ui_set_label_text(self._view_id.encode('utf-8'), (value or '').encode('utf-8'))
    
    @property
    def font(self):
        """字体"""
        return self._font if hasattr(self, '_font') else Font('System', 17)
    
    @font.setter
    def font(self, value):
        """设置字体"""
        lib = _init_lib()
        if not lib:
            return
        
        self._font = value
        name, size = parse_font(value)
        lib.ui_set_font(self._view_id.encode('utf-8'), name.encode('utf-8'), size)
    
    @property
    def text_color(self):
        """文本颜色"""
        return self._text_color if hasattr(self, '_text_color') else 'black'
    
    @text_color.setter
    def text_color(self, value):
        """设置文本颜色"""
        lib = _init_lib()
        if not lib:
            return
        
        self._text_color = value
        r, g, b, a = parse_color(value)
        lib.ui_set_label_text_color(self._view_id.encode('utf-8'), r, g, b, a)
    
    @property
    def alignment(self) -> int:
        """文本对齐"""
        return self._alignment if hasattr(self, '_alignment') else ALIGN_LEFT
    
    @alignment.setter
    def alignment(self, value: int):
        """设置文本对齐"""
        lib = _init_lib()
        if not lib:
            return
        
        self._alignment = value
        lib.ui_set_label_alignment(self._view_id.encode('utf-8'), value)
    
    @property
    def number_of_lines(self) -> int:
        """行数 (0表示不限制)"""
        return self._number_of_lines if hasattr(self, '_number_of_lines') else 0
    
    @number_of_lines.setter
    def number_of_lines(self, value: int):
        """设置行数"""
        lib = _init_lib()
        if not lib:
            return
        self._number_of_lines = value
        lib.ui_set_label_number_of_lines(self._view_id.encode('utf-8'), value)
    
    @property
    def line_break_mode(self) -> int:
        """换行/截断模式 (LB_*)"""
        return getattr(self, '_line_break_mode', LB_TRUNCATE_TAIL)
    
    @line_break_mode.setter
    def line_break_mode(self, value: int):
        lib = _init_lib()
        if lib:
            self._line_break_mode = value
            lib.ui_set_label_line_break_mode(self._view_id.encode('utf-8'), value)
    
    @property
    def scales_font(self) -> bool:
        """是否自动缩小字体适应宽度"""
        return getattr(self, '_scales_font', False)
    
    @scales_font.setter
    def scales_font(self, value: bool):
        lib = _init_lib()
        if lib:
            self._scales_font = bool(value)
            lib.ui_set_label_adjusts_font_size_to_fit(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def min_font_scale(self) -> float:
        """最小字体缩放比例 (0.0-1.0)"""
        return getattr(self, '_min_font_scale', 0.0)
    
    @min_font_scale.setter
    def min_font_scale(self, value: float):
        lib = _init_lib()
        if lib:
            self._min_font_scale = max(0.0, min(1.0, float(value)))
            lib.ui_set_label_minimum_scale_factor(self._view_id.encode('utf-8'), self._min_font_scale)


# ==================== TextField ====================

class TextField(View):
    """
    单行文本输入组件
    
    示例:
        field = ui.TextField()
        field.frame = (10, 50, 200, 32)
        field.placeholder = "输入文本"
        field.action = lambda sender: print(sender.text)
    """
    
    def __init__(self, frame=None, text='', placeholder='', **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        
        view_id_ptr = lib.ui_create_textfield()
        if not view_id_ptr:
            raise RuntimeError("创建文本框失败")
        
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        
        self._subviews = []
        self._callbacks = {}
        
        # 设置frame
        if frame:
            self.frame = frame
        
        # ✅ 支持在__init__中设置text和placeholder
        if text:
            self.text = text
        if placeholder:
            self.placeholder = placeholder
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def text(self) -> str:
        """文本内容"""
        lib = _init_lib()
        if not lib:
            return ""
        
        text_ptr = lib.ui_get_textfield_text(self._view_id.encode('utf-8'))
        if not text_ptr:
            return ""
        
        text = ctypes.string_at(text_ptr).decode('utf-8')
        lib.ui_free_string(text_ptr)
        return text
    
    @text.setter
    def text(self, value: str):
        """设置文本"""
        lib = _init_lib()
        if not lib:
            return
        
        lib.ui_set_textfield_text(self._view_id.encode('utf-8'), value.encode('utf-8'))
    
    @property
    def placeholder(self) -> str:
        """占位符文本"""
        return self._placeholder if hasattr(self, '_placeholder') else ""
    
    @placeholder.setter
    def placeholder(self, value: str):
        """设置占位符"""
        lib = _init_lib()
        if not lib:
            return
        
        self._placeholder = value
        lib.ui_set_textfield_placeholder(self._view_id.encode('utf-8'), value.encode('utf-8'))
    
    @property
    def text_color(self):
        """文本颜色"""
        return self._text_color if hasattr(self, '_text_color') else 'black'
    
    @text_color.setter
    def text_color(self, value):
        """设置文本颜色"""
        lib = _init_lib()
        if not lib:
            return
        
        self._text_color = value
        r, g, b, a = parse_color(value)
        lib.ui_set_textfield_text_color(self._view_id.encode('utf-8'), r, g, b, a)
    
    @property
    def alignment(self) -> int:
        """文本对齐"""
        return self._alignment if hasattr(self, '_alignment') else ALIGN_LEFT
    
    @alignment.setter
    def alignment(self, value: int):
        """设置文本对齐"""
        lib = _init_lib()
        if not lib:
            return
        
        self._alignment = value
        lib.ui_set_textfield_alignment(self._view_id.encode('utf-8'), value)
    
    @property
    def secure(self) -> bool:
        """是否为密码输入"""
        return self._secure if hasattr(self, '_secure') else False
    
    @secure.setter
    def secure(self, value: bool):
        """设置是否为密码输入"""
        lib = _init_lib()
        if not lib:
            return
        
        self._secure = value
        lib.ui_set_textfield_secure(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def keyboard_type(self) -> int:
        """键盘类型"""
        return self._keyboard_type if hasattr(self, '_keyboard_type') else 0  # UIKeyboardType.default
    
    @keyboard_type.setter
    def keyboard_type(self, value: int):
        """设置键盘类型"""
        lib = _init_lib()
        if not lib:
            return
        
        self._keyboard_type = value
        lib.ui_set_textfield_keyboard_type(self._view_id.encode('utf-8'), value)
    
    @property
    def action(self):
        """编辑完成回调"""
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        """设置编辑完成回调"""
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)

    @property
    def began_editing(self):
        return self._callbacks.get('began_editing')

    @began_editing.setter
    def began_editing(self, func):
        cid = str(uuid.uuid4())
        _callbacks[cid] = lambda: func(self)
        self._callbacks['began_editing'] = func
        self._register_callback('began_editing', cid)

    @property
    def ended_editing(self):
        return self._callbacks.get('ended_editing')

    @ended_editing.setter
    def ended_editing(self, func):
        cid = str(uuid.uuid4())
        _callbacks[cid] = lambda: func(self)
        self._callbacks['ended_editing'] = func
        self._register_callback('ended_editing', cid)

    @property
    def autocapitalization_type(self):
        return getattr(self, '_autocap_type', 0)

    @autocapitalization_type.setter
    def autocapitalization_type(self, value):
        self._autocap_type = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textfield_autocapitalization_type'):
            lib.ui_set_textfield_autocapitalization_type(self._view_id.encode('utf-8'), int(value))

    @property
    def autocorrection_type(self):
        return getattr(self, '_autocorrect_type', 0)

    @autocorrection_type.setter
    def autocorrection_type(self, value):
        self._autocorrect_type = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textfield_autocorrection_type'):
            lib.ui_set_textfield_autocorrection_type(self._view_id.encode('utf-8'), int(value))

    @property
    def spellchecking_type(self):
        return getattr(self, '_spellcheck_type', 0)

    @spellchecking_type.setter
    def spellchecking_type(self, value):
        self._spellcheck_type = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textfield_spellchecking_type'):
            lib.ui_set_textfield_spellchecking_type(self._view_id.encode('utf-8'), int(value))

    @property
    def clear_button_mode(self):
        return getattr(self, '_clear_btn_mode', 0)

    @clear_button_mode.setter
    def clear_button_mode(self, value):
        self._clear_btn_mode = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textfield_clear_button_mode'):
            lib.ui_set_textfield_clear_button_mode(self._view_id.encode('utf-8'), int(value))

    @property
    def return_key_type(self):
        return getattr(self, '_return_key_type', 0)

    @return_key_type.setter
    def return_key_type(self, value):
        self._return_key_type = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textfield_return_key_type'):
            lib.ui_set_textfield_return_key_type(self._view_id.encode('utf-8'), int(value))


# ==================== TextView ====================

class TextView(View):
    """
    多行文本输入组件
    
    示例:
        tv = ui.TextView()
        tv.frame = (10, 10, 280, 120)
        tv.text = "多行文本..."
        tv.editable = True
    """

    def __init__(self, frame=None, text='', **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_textview()
        if not view_id_ptr:
            raise RuntimeError("创建多行文本框失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        if text:
            self.text = text
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    @property
    def text(self) -> str:
        lib = _init_lib()
        if not lib:
            return ""
        text_ptr = lib.ui_get_textview_text(self._view_id.encode('utf-8'))
        if not text_ptr:
            return ""
        t = ctypes.string_at(text_ptr).decode('utf-8')
        lib.ui_free_string(text_ptr)
        return t

    @text.setter
    def text(self, value: str):
        lib = _init_lib()
        if lib:
            lib.ui_set_textview_text(self._view_id.encode('utf-8'), (value or '').encode('utf-8'))

    @property
    def editable(self) -> bool:
        return getattr(self, '_editable', True)

    @editable.setter
    def editable(self, value: bool):
        self._editable = bool(value)
        lib = _init_lib()
        if lib:
            lib.ui_set_textview_editable(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def selectable(self) -> bool:
        return getattr(self, '_selectable', True)

    @selectable.setter
    def selectable(self, value: bool):
        self._selectable = bool(value)
        lib = _init_lib()
        if lib:
            lib.ui_set_textview_selectable(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def text_color(self):
        return getattr(self, '_text_color', 'black')

    @text_color.setter
    def text_color(self, value):
        self._text_color = value
        lib = _init_lib()
        if not lib:
            return
        r, g, b, a = parse_color(value)
        lib.ui_set_textview_text_color(self._view_id.encode('utf-8'), r, g, b, a)

    @property
    def font(self):
        return getattr(self, '_font', (' ', 17))

    @font.setter
    def font(self, value):
        self._font = value
        lib = _init_lib()
        if lib:
            name, size = parse_font(value)
            lib.ui_set_font(self._view_id.encode('utf-8'), name.encode('utf-8'), size)

    @property
    def delegate(self):
        """兼容 Pythonista：delegate 可设为带 textview_did_begin_editing、textview_did_end_editing 方法的对象"""
        return getattr(self, '_delegate', None)

    @delegate.setter
    def delegate(self, value):
        self._delegate = value
        if value is None:
            return
        lib = _init_lib()
        if not lib:
            return
        if hasattr(value, 'textview_did_begin_editing'):
            cid = str(uuid.uuid4())
            _callbacks[cid] = (lambda d: lambda: d.textview_did_begin_editing())(value)
            self._register_callback('began_editing', cid)
        if hasattr(value, 'textview_did_end_editing'):
            cid = str(uuid.uuid4())
            _callbacks[cid] = (lambda d: lambda: d.textview_did_end_editing())(value)
            self._register_callback('ended_editing', cid)

    @property
    def began_editing(self):
        return self._callbacks.get('began_editing')

    @began_editing.setter
    def began_editing(self, func):
        cid = str(uuid.uuid4())
        _callbacks[cid] = lambda: func(self)
        self._callbacks['began_editing'] = func
        self._register_callback('began_editing', cid)

    @property
    def ended_editing(self):
        return self._callbacks.get('ended_editing')

    @ended_editing.setter
    def ended_editing(self, func):
        cid = str(uuid.uuid4())
        _callbacks[cid] = lambda: func(self)
        self._callbacks['ended_editing'] = func
        self._register_callback('ended_editing', cid)

    @property
    def selected_range(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_textview_selected_range'):
            loc, length = ctypes.c_int32(), ctypes.c_int32()
            lib.ui_get_textview_selected_range(self._view_id.encode('utf-8'), ctypes.byref(loc), ctypes.byref(length))
            return (loc.value, length.value)
        return (0, 0)

    @selected_range.setter
    def selected_range(self, value):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textview_selected_range'):
            lib.ui_set_textview_selected_range(self._view_id.encode('utf-8'), int(value[0]), int(value[1]))

    @property
    def content_size(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_textview_content_size'):
            w, h = ctypes.c_double(), ctypes.c_double()
            lib.ui_get_textview_content_size(self._view_id.encode('utf-8'), ctypes.byref(w), ctypes.byref(h))
            return Size(w.value, h.value)
        return Size(0, 0)

    @property
    def content_offset(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_textview_content_offset'):
            x, y = ctypes.c_double(), ctypes.c_double()
            lib.ui_get_textview_content_offset(self._view_id.encode('utf-8'), ctypes.byref(x), ctypes.byref(y))
            return Point(x.value, y.value)
        return Point(0, 0)

    @content_offset.setter
    def content_offset(self, value):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textview_content_offset'):
            lib.ui_set_textview_content_offset(self._view_id.encode('utf-8'), float(value[0]), float(value[1]))

    @property
    def alignment(self):
        return getattr(self, '_alignment', ALIGN_LEFT)

    @alignment.setter
    def alignment(self, value):
        self._alignment = int(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_textview_alignment'):
            lib.ui_set_textview_alignment(self._view_id.encode('utf-8'), int(value))

    @property
    def auto_content_inset(self):
        return getattr(self, '_auto_content_inset', True)

    @auto_content_inset.setter
    def auto_content_inset(self, value):
        self._auto_content_inset = bool(value)


# ==================== ImageView ====================

class ImageView(View):
    """
    图片显示组件
    
    示例:
        img_view = ui.ImageView()
        img_view.frame = (10, 10, 200, 200)
        img_view.image = ui.Image.named('photo.jpg')
    """
    
    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        
        view_id_ptr = lib.ui_create_imageview()
        if not view_id_ptr:
            raise RuntimeError("创建图片视图失败")
        
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        
        self._subviews = []
        self._callbacks = {}
        self._image = None
        
        # 设置frame
        if frame:
            self.frame = frame
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def image(self):
        """图片对象"""
        return self._image
    
    @image.setter
    def image(self, value):
        """设置图片（支持PIL.Image、文件路径等）"""
        lib = _init_lib()
        if not lib:
            return
        
        self._image = value
        
        # 尝试转换为bytes
        image_data = None
        if hasattr(value, '_data') and isinstance(getattr(value, '_data', None), bytes):  # ui.Image
            image_data = value._data
        elif hasattr(value, 'save'):  # PIL.Image对象
            buffer = BytesIO()
            value.save(buffer, format='PNG')
            image_data = buffer.getvalue()
        elif isinstance(value, bytes):
            image_data = value
        elif isinstance(value, str):  # 文件路径
            try:
                with open(value, 'rb') as f:
                    image_data = f.read()
            except Exception:
                pass
        
        if image_data and len(image_data) > 0:
            buf = (ctypes.c_uint8 * len(image_data)).from_buffer_copy(image_data)
            lib.ui_set_imageview_image(
                self._view_id.encode('utf-8'),
                ctypes.cast(buf, ctypes.c_void_p),
                len(image_data)
            )


# ==================== WebView ====================

class WebView(View):
    """
    网页视图
    
    示例:
        wv = ui.WebView()
        wv.frame = (0, 0, 320, 400)
        wv.load_url('https://www.apple.com')
        # 或 wv.load_html('<h1>Hello</h1>')
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_web_view()
        if not view_id_ptr:
            raise RuntimeError("创建网页视图失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    def load_url(self, url: str):
        lib = _init_lib()
        if lib:
            lib.ui_web_view_load_url(self._view_id.encode('utf-8'), url.encode('utf-8'))

    def load_from_url(self, url: str):
        """从 URL 异步加载图片"""
        lib = _init_lib()
        if lib:
            lib.ui_imageview_load_from_url(self._view_id.encode('utf-8'), url.encode('utf-8'))
    
    def load_html(self, html: str, base_url: Optional[str] = None):
        lib = _init_lib()
        if not lib:
            return
        base_ptr = base_url.encode('utf-8') if base_url else None
        lib.ui_web_view_load_html(
            self._view_id.encode('utf-8'),
            html.encode('utf-8'),
            base_ptr
        )
    
    def go_back(self):
        lib = _init_lib()
        if lib:
            lib.ui_web_view_go_back(self._view_id.encode('utf-8'))
    
    def go_forward(self):
        lib = _init_lib()
        if lib:
            lib.ui_web_view_go_forward(self._view_id.encode('utf-8'))
    
    def reload(self):
        lib = _init_lib()
        if lib:
            lib.ui_web_view_reload(self._view_id.encode('utf-8'))
    
    def stop(self):
        lib = _init_lib()
        if lib:
            lib.ui_web_view_stop(self._view_id.encode('utf-8'))
    
    def eval_js(self, script: str, callback: Optional[Callable[[Optional[str]], None]] = None) -> None:
        """执行 JavaScript。若有 callback，异步回调 result（str 或 None）"""
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_web_view_eval_js'):
            if callback:
                try:
                    callback(None)
                except Exception:
                    pass
            return
        if callback:
            cid = str(uuid.uuid4())
            def _cb(result=None):
                try:
                    callback(result)
                except Exception:
                    pass
            _callbacks[cid] = _cb
            lib.ui_web_view_eval_js(
                self._view_id.encode('utf-8'),
                script.encode('utf-8'),
                cid.encode('utf-8')
            )
        else:
            lib.ui_web_view_eval_js(
                self._view_id.encode('utf-8'),
                script.encode('utf-8'),
                None
            )


# ==================== ActivityIndicator ====================

ACTIVITY_INDICATOR_STYLE_GRAY = 0
ACTIVITY_INDICATOR_STYLE_WHITE = 1
ACTIVITY_INDICATOR_STYLE_WHITE_LARGE = 2


class ActivityIndicator(View):
    """
    加载指示器
    
    示例:
        ai = ui.ActivityIndicator()
        ai.frame = (150, 200, 37, 37)
        ai.style = ui.ACTIVITY_INDICATOR_STYLE_WHITE_LARGE
        ai.animating = True
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_activity_indicator()
        if not view_id_ptr:
            raise RuntimeError("创建加载指示器失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        self._style = ACTIVITY_INDICATOR_STYLE_GRAY
        self._animating = False
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    @property
    def animating(self) -> bool:
        return getattr(self, '_animating', False)

    @animating.setter
    def animating(self, value: bool):
        self._animating = bool(value)
        lib = _init_lib()
        if lib:
            lib.ui_set_activity_indicator_animating(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def style(self) -> int:
        return getattr(self, '_style', ACTIVITY_INDICATOR_STYLE_GRAY)

    @style.setter
    def style(self, value: int):
        self._style = value
        lib = _init_lib()
        if lib:
            lib.ui_set_activity_indicator_style(self._view_id.encode('utf-8'), value)
    
    @property
    def hides_when_stopped(self) -> bool:
        return getattr(self, '_hides_when_stopped', True)
    
    @hides_when_stopped.setter
    def hides_when_stopped(self, value: bool):
        lib = _init_lib()
        if lib:
            self._hides_when_stopped = bool(value)
            lib.ui_set_activity_indicator_hides_when_stopped(self._view_id.encode('utf-8'), 1 if value else 0)
    
    def start(self):
        self.animating = True
    
    def stop(self):
        self.animating = False
    
    def start_animating(self):
        self.animating = True
    
    def stop_animating(self):
        self.animating = False


# ==================== TableView ====================

class TableView(View):
    """
    表格视图
    
    示例:
        tv = ui.TableView()
        tv.frame = (0, 0, 320, 400)
        tv.data_source = [{"title": "选项1"}, {"title": "选项2", "subtitle": "说明"}]
        tv.action = lambda sender, section, row: print(section, row)
        tv.reload_data()
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_table_view()
        if not view_id_ptr:
            raise RuntimeError("创建表格视图失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        self._data_source = []
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    def _rows_to_json(self, rows) -> str:
        import json
        if not rows:
            return "[]"
        out = []
        for item in rows:
            if isinstance(item, dict):
                out.append({"title": str(item.get("title", "")), "subtitle": str(item.get("subtitle", "")) if item.get("subtitle") else None})
            elif isinstance(item, (list, tuple)):
                out.append({"title": str(item[0]) if len(item) > 0 else "", "subtitle": str(item[1]) if len(item) > 1 else None})
            else:
                out.append({"title": str(item), "subtitle": None})
        return json.dumps(out)

    @property
    def data_source(self):
        return self._data_source

    @data_source.setter
    def data_source(self, value):
        self._data_source = value if isinstance(value, list) else list(value) if value else []
        lib = _init_lib()
        if lib:
            lib.ui_set_table_view_rows(self._view_id.encode('utf-8'), self._rows_to_json(self._data_source).encode('utf-8'))

    def reload_data(self):
        lib = _init_lib()
        if lib:
            lib.ui_set_table_view_rows(self._view_id.encode('utf-8'), self._rows_to_json(self._data_source).encode('utf-8'))
            lib.ui_table_view_reload(self._view_id.encode('utf-8'))

    @property
    def action(self):
        return self._callbacks.get('action')

    @action.setter
    def action(self, func: Callable):
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda s, r: func(self, s, r)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)

    @property
    def delegate(self):
        """兼容 Pythonista：delegate 可设为带 tableview_did_select 方法的对象"""
        return getattr(self, '_delegate', None)

    @delegate.setter
    def delegate(self, value):
        self._delegate = value
        if value is not None and hasattr(value, 'tableview_did_select'):
            self.action = lambda sender, section, row: value.tableview_did_select(sender, section, row)

    @property
    def editing(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_table_view_editing'):
            return lib.ui_get_table_view_editing(self._view_id.encode('utf-8')) != 0
        return False

    @editing.setter
    def editing(self, value):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_table_view_editing'):
            lib.ui_set_table_view_editing(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def row_height(self):
        return getattr(self, '_row_height', 44.0)

    @row_height.setter
    def row_height(self, value):
        self._row_height = float(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_table_view_row_height'):
            lib.ui_set_table_view_row_height(self._view_id.encode('utf-8'), float(value))

    @property
    def separator_color(self):
        return getattr(self, '_separator_color', None)

    @separator_color.setter
    def separator_color(self, value):
        self._separator_color = value
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_table_view_separator_color'):
            r, g, b, a = parse_color(value)
            lib.ui_set_table_view_separator_color(self._view_id.encode('utf-8'), r, g, b, a)

    @property
    def allows_selection(self):
        return getattr(self, '_allows_selection', True)

    @allows_selection.setter
    def allows_selection(self, value):
        self._allows_selection = bool(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_table_view_allows_selection'):
            lib.ui_set_table_view_allows_selection(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def allows_multiple_selection(self):
        return getattr(self, '_allows_multi_sel', False)

    @allows_multiple_selection.setter
    def allows_multiple_selection(self, value):
        self._allows_multi_sel = bool(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_table_view_allows_multiple_selection'):
            lib.ui_set_table_view_allows_multiple_selection(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def selected_row(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_table_view_selected_row'):
            sec, row = ctypes.c_int32(), ctypes.c_int32()
            lib.ui_get_table_view_selected_row(self._view_id.encode('utf-8'), ctypes.byref(sec), ctypes.byref(row))
            if sec.value < 0:
                return None
            return (sec.value, row.value)
        return None

    @property
    def delete_enabled(self):
        return getattr(self, '_delete_enabled', True)

    @delete_enabled.setter
    def delete_enabled(self, value):
        self._delete_enabled = bool(value)

    @property
    def move_enabled(self):
        return getattr(self, '_move_enabled', False)

    @move_enabled.setter
    def move_enabled(self, value):
        self._move_enabled = bool(value)


class ListDataSource:
    """
    TableView 数据源协议
    子类实现 tableview_number_of_sections, tableview_number_of_rows, tableview_cell_for_row 等
    """
    def __init__(self):
        self.items = []
    
    def tableview_number_of_sections(self, tableview) -> int:
        return 1
    
    def tableview_number_of_rows(self, tableview, section: int) -> int:
        return len(self.items) if section == 0 else 0
    
    def tableview_cell_for_row(self, tableview, section: int, row: int):
        return None  # 子类实现
    
    def tableview_did_select(self, tableview, section: int, row: int):
        pass
    
    def reload(self):
        pass


class TableViewCell(View):
    """表格行单元，兼容 Pythonista"""
    def __init__(self, style='default', **kwargs):
        super().__init__(**kwargs)
        self._text_label = Label()
        self._detail_text_label = Label()
        self.accessory_type = 0
        self.text_label = self._text_label
        self.detail_text_label = self._detail_text_label


def _trigger_table_callback(callback_id: str, section: int, row: int):
    """由 Swift 调用的 TableView 行选择回调"""
    if callback_id in _callbacks:
        try:
            _callbacks[callback_id](section, row)
        except Exception as e:
            print(f"❌ [ui] TableView 回调异常: {e}")


# ==================== Switch ====================

class Switch(View):
    """
    开关组件
    
    示例:
        switch = ui.Switch()
        switch.frame = (10, 10, 51, 31)
        switch.value = True
        switch.action = lambda sender: print(sender.value)
    """
    
    def __init__(self, frame=None, value=False, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        
        view_id_ptr = lib.ui_create_switch()
        if not view_id_ptr:
            raise RuntimeError("创建开关失败")
        
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        
        self._subviews = []
        self._callbacks = {}
        
        # 设置frame
        if frame:
            self.frame = frame
        
        # ✅ 支持在__init__中设置value
        if value:
            self.value = value
        
        # ✅ 支持其他属性
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def value(self) -> bool:
        """开关状态"""
        lib = _init_lib()
        if not lib:
            return False
        
        return lib.ui_get_switch_value(self._view_id.encode('utf-8')) != 0
    
    @value.setter
    def value(self, val: bool):
        """设置开关状态"""
        lib = _init_lib()
        if not lib:
            return
        
        lib.ui_set_switch_value(self._view_id.encode('utf-8'), 1 if val else 0)
    
    @property
    def action(self):
        """值改变回调"""
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        """设置值改变回调"""
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)

    @property
    def enabled(self) -> bool:
        """是否启用（Pythonista 兼容）。禁用时灰显且不可操作"""
        return getattr(self, '_enabled', True)

    @enabled.setter
    def enabled(self, value: bool):
        self._enabled = bool(value)
        lib = _init_lib()
        if lib:
            lib.ui_set_user_interaction_enabled(self._view_id.encode('utf-8'), 1 if value else 0)


# ==================== Slider ====================

# DatePicker mode constants (Pythonista compatible)
DATE_PICKER_MODE_TIME = 0
DATE_PICKER_MODE_DATE = 1
DATE_PICKER_MODE_DATE_AND_TIME = 2
DATE_PICKER_MODE_COUNTDOWN = 3


class Slider(View):
    """
    滑块组件
    
    示例:
        slider = ui.Slider()
        slider.frame = (10, 10, 200, 31)
        slider.value = 0.5
        slider.action = lambda sender: print(sender.value)
    """
    
    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_slider()
        if not view_id_ptr:
            raise RuntimeError("创建滑块失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        else:
            self.frame = (0, 0, 200, 31)
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def value(self) -> float:
        lib = _init_lib()
        if not lib:
            return 0.0
        return lib.ui_get_slider_value(self._view_id.encode('utf-8'))
    
    @value.setter
    def value(self, val: float):
        lib = _init_lib()
        if not lib:
            return
        v = max(0.0, min(1.0, float(val)))
        lib.ui_set_slider_value(self._view_id.encode('utf-8'), ctypes.c_float(v))
    
    @property
    def continuous(self) -> bool:
        return getattr(self, '_continuous', True)
    
    @continuous.setter
    def continuous(self, value: bool):
        self._continuous = value
        lib = _init_lib()
        if lib:
            lib.ui_set_slider_continuous(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def action(self):
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)


class SegmentedControl(View):
    """
    分段控制器
    
    示例:
        seg = ui.SegmentedControl()
        seg.frame = (10, 10, 200, 32)
        seg.segments = ['选项1', '选项2', '选项3']
        seg.selected_index = 0
        seg.action = lambda sender: print(sender.segments[sender.selected_index])
    """
    
    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_segmented_control()
        if not view_id_ptr:
            raise RuntimeError("创建分段控制器失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        else:
            self.frame = (0, 0, 120, 32)
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def segments(self) -> List[str]:
        seg_str = getattr(self, '_segments_str', '')
        return seg_str.split('\n') if seg_str else []
    
    @segments.setter
    def segments(self, value):
        lib = _init_lib()
        if not lib:
            return
        if isinstance(value, (list, tuple)):
            seg_str = '\n'.join(str(s) for s in value)
        else:
            seg_str = str(value)
        self._segments_str = seg_str
        lib.ui_set_segmented_control_segments(self._view_id.encode('utf-8'), seg_str.encode('utf-8'))
    
    @property
    def selected_index(self) -> int:
        lib = _init_lib()
        if not lib:
            return -1
        return lib.ui_get_segmented_control_selected_index(self._view_id.encode('utf-8'))
    
    @selected_index.setter
    def selected_index(self, value: int):
        lib = _init_lib()
        if not lib:
            return
        lib.ui_set_segmented_control_selected_index(self._view_id.encode('utf-8'), value)
    
    @property
    def action(self):
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)


class DatePicker(View):
    """
    日期时间选择器
    
    示例:
        dp = ui.DatePicker()
        dp.frame = (10, 10, 300, 200)
        dp.mode = ui.DATE_PICKER_MODE_DATE
        dp.action = lambda sender: print(sender.date)
    """
    
    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_date_picker()
        if not view_id_ptr:
            raise RuntimeError("创建日期选择器失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        else:
            self.frame = (0, 0, 320, 216)
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
    
    @property
    def date(self):
        """返回 (year, month, day, hour, minute, second) 元组，兼容 datetime"""
        import datetime
        lib = _init_lib()
        if not lib:
            return datetime.datetime.now()
        ts = lib.ui_get_date_picker_date(self._view_id.encode('utf-8'))
        return datetime.datetime.fromtimestamp(ts)
    
    @date.setter
    def date(self, value):
        lib = _init_lib()
        if not lib:
            return
        import datetime
        if hasattr(value, 'timestamp'):
            ts = value.timestamp()
        elif isinstance(value, (tuple, list)) and len(value) >= 6:
            d = datetime.datetime(value[0], value[1], value[2], value[3], value[4], value[5])
            ts = d.timestamp()
        else:
            ts = 0
        lib.ui_set_date_picker_date(self._view_id.encode('utf-8'), ts)
    
    @property
    def mode(self) -> int:
        return getattr(self, '_mode', DATE_PICKER_MODE_DATE)
    
    @mode.setter
    def mode(self, value: int):
        self._mode = value
        lib = _init_lib()
        if lib:
            lib.ui_set_date_picker_mode(self._view_id.encode('utf-8'), value)
    
    @property
    def enabled(self) -> bool:
        """是否启用"""
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_date_picker_enabled') and lib.ui_get_date_picker_enabled:
            return lib.ui_get_date_picker_enabled(self._view_id.encode('utf-8')) != 0
        return True
    
    @enabled.setter
    def enabled(self, value: bool):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_date_picker_enabled') and lib.ui_set_date_picker_enabled:
            lib.ui_set_date_picker_enabled(self._view_id.encode('utf-8'), 1 if value else 0)
    
    @property
    def action(self):
        return self._callbacks.get('action')
    
    @action.setter
    def action(self, func: Callable):
        callback_id = str(uuid.uuid4())
        _callbacks[callback_id] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', callback_id)


# ==================== ProgressView ====================

class ProgressView(View):
    """
    进度条组件，兼容 Pythonista 的 ui.ProgressView

    示例:
        pv = ui.ProgressView()
        pv.frame = (10, 100, 300, 10)
        pv.progress = 0.5
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_progress_view()
        if not view_id_ptr:
            raise RuntimeError("创建进度条失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    @property
    def progress(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_progress_view_progress'):
            return lib.ui_get_progress_view_progress(self._view_id.encode('utf-8'))
        return 0.0

    @progress.setter
    def progress(self, value):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_progress_view_progress'):
            lib.ui_set_progress_view_progress(self._view_id.encode('utf-8'), float(max(0.0, min(1.0, value))))

    @property
    def progress_tint_color(self):
        return getattr(self, '_progress_tint', None)

    @progress_tint_color.setter
    def progress_tint_color(self, value):
        self._progress_tint = value
        self._apply_tint_colors()

    @property
    def track_tint_color(self):
        return getattr(self, '_track_tint', None)

    @track_tint_color.setter
    def track_tint_color(self, value):
        self._track_tint = value
        self._apply_tint_colors()

    def _apply_tint_colors(self):
        lib = _init_lib()
        if not lib or not hasattr(lib, 'ui_set_progress_view_tint_colors'):
            return
        pr, pg, pb, pa = parse_color(self._progress_tint) if self._progress_tint else (0.0, 0.48, 1.0, 1.0)
        tr, tg, tb, ta = parse_color(self._track_tint) if self._track_tint else (0.9, 0.9, 0.9, 1.0)
        lib.ui_set_progress_view_tint_colors(self._view_id.encode('utf-8'), pr, pg, pb, pa, tr, tg, tb, ta)


# ==================== Stepper ====================

class Stepper(View):
    """
    步进器组件，兼容 Pythonista 的 ui.Stepper

    示例:
        s = ui.Stepper()
        s.frame = (10, 100, 94, 29)
        s.value = 5
        s.min_value = 0
        s.max_value = 100
        s.step_value = 1
        s.action = lambda sender: print(sender.value)
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_stepper()
        if not view_id_ptr:
            raise RuntimeError("创建步进器失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    @property
    def value(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_stepper_value'):
            return lib.ui_get_stepper_value(self._view_id.encode('utf-8'))
        return 0.0

    @value.setter
    def value(self, val):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_stepper_value'):
            lib.ui_set_stepper_value(self._view_id.encode('utf-8'), float(val))

    @property
    def min_value(self):
        return getattr(self, '_min_val', 0.0)

    @min_value.setter
    def min_value(self, val):
        self._min_val = float(val)
        self._apply_config()

    @property
    def max_value(self):
        return getattr(self, '_max_val', 100.0)

    @max_value.setter
    def max_value(self, val):
        self._max_val = float(val)
        self._apply_config()

    @property
    def step_value(self):
        return getattr(self, '_step_val', 1.0)

    @step_value.setter
    def step_value(self, val):
        self._step_val = float(val)
        self._apply_config()

    @property
    def wraps(self):
        return getattr(self, '_wraps', False)

    @wraps.setter
    def wraps(self, val):
        self._wraps = bool(val)
        self._apply_config()

    @property
    def continuous(self):
        return getattr(self, '_continuous', True)

    @continuous.setter
    def continuous(self, val):
        self._continuous = bool(val)
        self._apply_config()

    def _apply_config(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_stepper_config'):
            lib.ui_set_stepper_config(
                self._view_id.encode('utf-8'),
                float(getattr(self, '_min_val', 0.0)),
                float(getattr(self, '_max_val', 100.0)),
                float(getattr(self, '_step_val', 1.0)),
                1 if getattr(self, '_wraps', False) else 0,
                1 if getattr(self, '_continuous', True) else 0,
            )

    @property
    def action(self):
        return self._callbacks.get('action')

    @action.setter
    def action(self, func):
        cid = str(uuid.uuid4())
        _callbacks[cid] = lambda: func(self)
        self._callbacks['action'] = func
        self._register_callback('action', cid)


# ==================== NavigationView ====================

class NavigationView(View):
    """
    导航视图，支持 push_view / pop_view
    兼容 Pythonista 的 ui.NavigationView
    """
    def __init__(self, view: View = None, **kwargs):
        super().__init__(**kwargs)
        self._view_stack = []
        self._navigation_bar_hidden = False
        self._bar_tint_color = None
        self._title_color = None
        if view:
            self._view_stack.append(view)
            self.add_subview(view)
    
    @property
    def navigation_bar_hidden(self) -> bool:
        return getattr(self, '_navigation_bar_hidden', False)
    
    @navigation_bar_hidden.setter
    def navigation_bar_hidden(self, value: bool):
        self._navigation_bar_hidden = bool(value)
    
    @property
    def bar_tint_color(self):
        return getattr(self, '_bar_tint_color', None)
    
    @bar_tint_color.setter
    def bar_tint_color(self, value):
        self._bar_tint_color = value
    
    @property
    def title_color(self):
        return getattr(self, '_title_color', None)
    
    @title_color.setter
    def title_color(self, value):
        self._title_color = value
    
    def push_view(self, view: View, animated: bool = True):
        """压入新视图"""
        if self._view_stack:
            self._view_stack[-1].hidden = True
        self._view_stack.append(view)
        self.add_subview(view)
    
    def pop_view(self, animated: bool = True):
        """弹出当前视图"""
        if len(self._view_stack) <= 1:
            return
        top = self._view_stack.pop()
        self.remove_subview(top)
        if self._view_stack:
            self._view_stack[-1].hidden = False


# ==================== ScrollView（滚动视图）====================

class ScrollView(View):
    """
    滚动视图，兼容 Pythonista 的 ui.ScrollView
    可容纳超出可见区域的子视图并支持滚动

    示例:
        sv = ui.ScrollView()
        sv.frame = (0, 0, 300, 400)
        sv.content_size = (300, 800)
        label = ui.Label()
        label.frame = (10, 10, 280, 780)
        label.text = "长文本..."
        sv.add_subview(label)
        v.add_subview(sv)
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")
        view_id_ptr = lib.ui_create_scroll_view()
        if not view_id_ptr:
            raise RuntimeError("创建滚动视图失败")
        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)
        self._subviews = []
        self._callbacks = {}
        self._bounces = True
        if frame:
            self.frame = frame
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    @property
    def content_size(self) -> Tuple[float, float]:
        lib = _init_lib()
        if not lib:
            return (0, 0)
        arr = (ctypes.c_double * 2)()
        lib.ui_get_scroll_view_content_size(self._view_id.encode('utf-8'), arr)
        return (float(arr[0]), float(arr[1]))

    @content_size.setter
    def content_size(self, value):
        lib = _init_lib()
        if not lib:
            return
        w, h = value[0], value[1]
        lib.ui_set_scroll_view_content_size(self._view_id.encode('utf-8'), w, h)

    @property
    def content_offset(self) -> Tuple[float, float]:
        lib = _init_lib()
        if not lib:
            return (0, 0)
        arr = (ctypes.c_double * 2)()
        lib.ui_get_scroll_view_content_offset(self._view_id.encode('utf-8'), arr)
        return (float(arr[0]), float(arr[1]))

    @content_offset.setter
    def content_offset(self, value):
        lib = _init_lib()
        if not lib:
            return
        x, y = value[0], value[1]
        lib.ui_set_scroll_view_content_offset(self._view_id.encode('utf-8'), x, y)

    @property
    def bounces(self) -> bool:
        return getattr(self, '_bounces', True)

    @bounces.setter
    def bounces(self, value: bool):
        self._bounces = bool(value)
        lib = _init_lib()
        if lib:
            lib.ui_set_scroll_view_bounces(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def always_bounce_horizontal(self) -> bool:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_scroll_view_always_bounce_horizontal') and lib.ui_get_scroll_view_always_bounce_horizontal:
            return lib.ui_get_scroll_view_always_bounce_horizontal(self._view_id.encode('utf-8')) != 0
        return False

    @always_bounce_horizontal.setter
    def always_bounce_horizontal(self, value: bool):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_always_bounce_horizontal') and lib.ui_set_scroll_view_always_bounce_horizontal:
            lib.ui_set_scroll_view_always_bounce_horizontal(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def always_bounce_vertical(self) -> bool:
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_scroll_view_always_bounce_vertical') and lib.ui_get_scroll_view_always_bounce_vertical:
            return lib.ui_get_scroll_view_always_bounce_vertical(self._view_id.encode('utf-8')) != 0
        return True

    @always_bounce_vertical.setter
    def always_bounce_vertical(self, value: bool):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_always_bounce_vertical') and lib.ui_set_scroll_view_always_bounce_vertical:
            lib.ui_set_scroll_view_always_bounce_vertical(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def delegate(self):
        """兼容 Pythonista：delegate 可设为带 scrollview_did_scroll 方法的对象或 callable(x, y)"""
        return getattr(self, '_delegate', None)

    @delegate.setter
    def delegate(self, value):
        self._delegate = value
        lib = _init_lib()
        if not lib:
            return
        if value is None:
            if hasattr(self, '_scrollview_did_scroll_cid'):
                _callbacks.pop(self._scrollview_did_scroll_cid, None)
            return
        cid = str(uuid.uuid4())
        if callable(value):
            def _cb(x, y):
                try:
                    value(x, y)
                except TypeError:
                    value()
        elif hasattr(value, 'scrollview_did_scroll'):
            def _cb(x, y):
                try:
                    value.scrollview_did_scroll(x, y)
                except TypeError:
                    value.scrollview_did_scroll()
        else:
            return
        _callbacks[cid] = _cb
        self._scrollview_did_scroll_cid = cid
        self._register_callback('scrollview_did_scroll', cid)

    @property
    def scroll_enabled(self) -> bool:
        """是否允许滚动"""
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_scroll_view_scroll_enabled') and lib.ui_get_scroll_view_scroll_enabled:
            return lib.ui_get_scroll_view_scroll_enabled(self._view_id.encode('utf-8')) != 0
        return True

    @scroll_enabled.setter
    def scroll_enabled(self, value: bool):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_scroll_enabled') and lib.ui_set_scroll_view_scroll_enabled:
            lib.ui_set_scroll_view_scroll_enabled(self._view_id.encode('utf-8'), 1 if value else 0)

    def scroll_to(self, x: float, y: float, animated: bool = True):
        lib = _init_lib()
        if lib:
            lib.ui_scroll_view_scroll_to(self._view_id.encode('utf-8'), x, y, 1 if animated else 0)
    
    @property
    def content_inset(self) -> Tuple[float, float, float, float]:
        """内容边距 (top, left, bottom, right)"""
        lib = _init_lib()
        if not lib:
            return (0, 0, 0, 0)
        arr = (ctypes.c_double * 4)()
        lib.ui_get_scroll_view_content_inset(self._view_id.encode('utf-8'), arr)
        return tuple(arr)
    
    @content_inset.setter
    def content_inset(self, value):
        lib = _init_lib()
        if not lib:
            return
        v = value if isinstance(value, (tuple, list)) else (0, 0, 0, 0)
        t = v[0] if len(v) > 0 else 0
        lf = v[1] if len(v) > 1 else 0
        b = v[2] if len(v) > 2 else 0
        r = v[3] if len(v) > 3 else 0
        lib.ui_set_scroll_view_content_inset(self._view_id.encode('utf-8'), t, lf, b, r)
    
    @property
    def paging_enabled(self) -> bool:
        """是否分页滚动"""
        return getattr(self, '_paging_enabled', False)
    
    @paging_enabled.setter
    def paging_enabled(self, value: bool):
        lib = _init_lib()
        if lib:
            self._paging_enabled = bool(value)
            lib.ui_set_scroll_view_paging_enabled(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def zoom_scale(self):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_get_scroll_view_zoom_scale'):
            return lib.ui_get_scroll_view_zoom_scale(self._view_id.encode('utf-8'))
        return 1.0

    @zoom_scale.setter
    def zoom_scale(self, value):
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_zoom_scale'):
            lib.ui_set_scroll_view_zoom_scale(self._view_id.encode('utf-8'), float(value))

    @property
    def min_zoom_scale(self):
        return getattr(self, '_min_zoom', 1.0)

    @min_zoom_scale.setter
    def min_zoom_scale(self, value):
        self._min_zoom = float(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_min_zoom_scale'):
            lib.ui_set_scroll_view_min_zoom_scale(self._view_id.encode('utf-8'), float(value))

    @property
    def max_zoom_scale(self):
        return getattr(self, '_max_zoom', 1.0)

    @max_zoom_scale.setter
    def max_zoom_scale(self, value):
        self._max_zoom = float(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_max_zoom_scale'):
            lib.ui_set_scroll_view_max_zoom_scale(self._view_id.encode('utf-8'), float(value))

    @property
    def shows_vertical_scroll_indicator(self):
        return getattr(self, '_shows_v_indicator', True)

    @shows_vertical_scroll_indicator.setter
    def shows_vertical_scroll_indicator(self, value):
        self._shows_v_indicator = bool(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_shows_vertical_indicator'):
            lib.ui_set_scroll_view_shows_vertical_indicator(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def shows_horizontal_scroll_indicator(self):
        return getattr(self, '_shows_h_indicator', True)

    @shows_horizontal_scroll_indicator.setter
    def shows_horizontal_scroll_indicator(self, value):
        self._shows_h_indicator = bool(value)
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_set_scroll_view_shows_horizontal_indicator'):
            lib.ui_set_scroll_view_shows_horizontal_indicator(self._view_id.encode('utf-8'), 1 if value else 0)


# ==================== Path（路径，用于自绘）====================

class Path:
    """
    路径类，兼容 Pythonista 的 ui.Path
    在 ImageContext 内使用
    """
    
    def __init__(self):
        self.line_width = 1.0
        self.line_cap_style = LINE_CAP_BUTT
        self.line_join_style = LINE_JOIN_MITER
    
    def add_arc(self, cx: float, cy: float, r: float, start: float, end: float, clockwise: bool = True):
        """添加圆弧。start/end 为弧度。"""
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_arc(cx, cy, r, start, end, 1 if clockwise else 0)
    
    def add_curve(self, end_x: float, end_y: float, cp1_x: float, cp1_y: float, cp2_x: float, cp2_y: float):
        """添加三次贝塞尔曲线"""
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_curve(end_x, end_y, cp1_x, cp1_y, cp2_x, cp2_y)
    
    def add_quad_curve(self, end_x: float, end_y: float, cp_x: float, cp_y: float):
        """添加二次贝塞尔曲线"""
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_quad_curve(end_x, end_y, cp_x, cp_y)
    
    def add_clip(self):
        """将当前路径设为裁剪区域"""
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_clip()
    
    def set_line_dash(self, sequence, phase: float = 0.0):
        """设置虚线样式。sequence 为长度列表，如 [4, 2]"""
        lib = _init_lib()
        if not lib or not sequence:
            return
        arr = (ctypes.c_double * len(sequence))(*[float(x) for x in sequence])
        lib.ui_draw_path_set_line_dash(arr, len(sequence), phase)
    
    @staticmethod
    def rect(x: float, y: float, w: float, h: float) -> 'Path':
        p = Path()
        p._scene_path_info = ('rect', x, y, w, h)
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_begin()
            lib.ui_draw_path_add_rect(x, y, w, h)
        return p
    
    @staticmethod
    def oval(x: float, y: float, w: float, h: float) -> 'Path':
        p = Path()
        p._scene_path_info = ('oval', x, y, w, h)
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_begin()
            lib.ui_draw_path_add_oval(x, y, w, h)
        return p
    
    @staticmethod
    def rounded_rect(x: float, y: float, w: float, h: float, corner_radius: float) -> 'Path':
        p = Path()
        p._scene_path_info = ('rect', x, y, w, h, corner_radius)
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_begin()
            lib.ui_draw_path_add_rounded_rect(x, y, w, h, corner_radius)
        return p
    
    def move_to(self, x: float, y: float):
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_move_to(x, y)
    
    def line_to(self, x: float, y: float):
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_line_to(x, y)
    
    def close(self):
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_close()
    
    def fill(self):
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_set_line_width(self.line_width)
            lib.ui_draw_path_fill()
    
    def stroke(self):
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_set_line_width(self.line_width)
            lib.ui_draw_path_set_line_cap(getattr(self, 'line_cap_style', LINE_CAP_BUTT))
            lib.ui_draw_path_set_line_join(getattr(self, 'line_join_style', LINE_JOIN_MITER))
            lib.ui_draw_path_stroke()

    def add_rect(self, x: float, y: float, w: float, h: float):
        if not hasattr(self, '_scene_path_info'):
            self._scene_path_info = ('rect', x, y, w, h)
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_rect(x, y, w, h)

    def add_oval(self, x: float, y: float, w: float, h: float):
        if not hasattr(self, '_scene_path_info'):
            self._scene_path_info = ('oval', x, y, w, h)
        lib = _init_lib()
        if lib:
            lib.ui_draw_path_add_oval(x, y, w, h)

    def copy(self) -> 'Path':
        """Return a copy of this path."""
        p = Path()
        p.line_width = self.line_width
        p.line_cap_style = self.line_cap_style
        p.line_join_style = self.line_join_style
        if hasattr(self, '_scene_path_info'):
            p._scene_path_info = self._scene_path_info
        return p

    def hit_test(self, x: float, y: float) -> bool:
        """Test if a point is inside the path bounds."""
        info = getattr(self, '_scene_path_info', None)
        if not info:
            return False
        ptype = info[0]
        if ptype in ('rect', 'oval') and len(info) >= 5:
            rx, ry, rw, rh = float(info[1]), float(info[2]), float(info[3]), float(info[4])
            return rx <= x <= rx + rw and ry <= y <= ry + rh
        return False

    def get_bounding_box(self) -> Rect:
        """Return the bounding rectangle of the path."""
        info = getattr(self, '_scene_path_info', None)
        if info and info[0] in ('rect', 'oval') and len(info) >= 5:
            return Rect(float(info[1]), float(info[2]), float(info[3]), float(info[4]))
        return Rect(0, 0, 0, 0)


# ==================== GState（绘图状态保存/恢复）====================

class GState:
    """with ui.GState(): 保存和恢复绘图状态"""
    
    def __enter__(self):
        lib = _init_lib()
        if lib:
            lib.ui_draw_gstate_save()
        return self
    
    def __exit__(self, *args):
        lib = _init_lib()
        if lib:
            lib.ui_draw_gstate_restore()
        return False


# ==================== ImageContext 与 Image ====================

class ImageContext:
    """
    离屏绘图上下文，兼容 Pythonista 的 ui.ImageContext
    with ui.ImageContext(100, 100) as ctx:
        ui.set_color('red')
        ui.fill_rect(0, 0, 50, 50)
        img = ctx.get_image()  # 可在 with 块内调用，会立即结束上下文并返回图像
    """
    
    def __init__(self, width: float, height: float):
        self.width = width
        self.height = height
        self._image = None
        self._did_begin = False
    
    def __enter__(self):
        lib = _init_lib()
        if lib and lib.ui_draw_begin_image_context(self.width, self.height):
            self._did_begin = True
            return self
        return None
    
    def _capture_image(self) -> None:
        """结束绘图上下文并将结果写入 self._image（仅当尚未捕获时执行）"""
        if not self._did_begin:
            return
        self._did_begin = False
        lib = _init_lib()
        if not lib:
            return
        if hasattr(lib, 'ui_draw_end_image_context_base64'):
            b64_ptr = lib.ui_draw_end_image_context_base64()
            if b64_ptr:
                try:
                    import base64
                    b64 = ctypes.string_at(b64_ptr).decode('utf-8')
                    lib.ui_free_string(b64_ptr)
                    self._image = Image.from_data(base64.b64decode(b64))
                except Exception:
                    lib.ui_free_string(b64_ptr)
            return
        path_ptr = lib.ui_draw_end_image_context()
        if path_ptr:
            path = ctypes.string_at(path_ptr).decode('utf-8')
            lib.ui_free_string(path_ptr)
            try:
                with open(path, 'rb') as f:
                    self._image = Image.from_data(f.read())
            except Exception:
                pass
            lib.ui_draw_cleanup_temp_path(path.encode('utf-8'))
    
    def get_image(self) -> Optional['Image']:
        """获取绘图结果。在 with 块内调用时会立即结束上下文并返回图像。"""
        if self._did_begin:
            self._capture_image()
        return self._image
    
    def __exit__(self, *args):
        if self._did_begin:
            self._capture_image()
        return False


class Image:
    """图像类，兼容 Pythonista 的 ui.Image"""
    
    def __init__(self, data: bytes = b''):
        self._data = data
    
    @classmethod
    def from_data(cls, data: bytes) -> 'Image':
        return cls(data)
    
    @classmethod
    def from_image_context(cls) -> 'Image':
        """Capture the current ImageContext content as an Image."""
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_draw_end_image_context_base64'):
            b64_ptr = lib.ui_draw_end_image_context_base64()
            if b64_ptr:
                try:
                    import base64
                    b64 = ctypes.string_at(b64_ptr).decode('utf-8')
                    lib.ui_free_string(b64_ptr)
                    return cls.from_data(base64.b64decode(b64))
                except Exception:
                    lib.ui_free_string(b64_ptr)
        return cls(b'')
    
    @classmethod
    def named(cls, name: str) -> 'Image':
        """从应用资源加载（暂简化实现）"""
        try:
            import os
            for base in (os.getcwd(), os.path.expanduser('~')):
                p = os.path.join(base, name)
                if os.path.isfile(p):
                    with open(p, 'rb') as f:
                        return cls.from_data(f.read())
        except Exception:
            pass
        return cls(b'')
    
    @property
    def size(self) -> Size:
        """图片尺寸"""
        if not self._data:
            return Size(0, 0)
        try:
            from PIL import Image as PILImage
            img = PILImage.open(BytesIO(self._data))
            return Size(img.width, img.height)
        except Exception:
            pass
        return Size(0, 0)
    
    def draw(self, x: float = 0, y: float = 0, width: float = None, height: float = None):
        """在 ImageContext 中绘制图片"""
        lib = _init_lib()
        if not lib or not self._data:
            return
        sz = self.size
        w = width if width is not None else sz.w
        h = height if height is not None else sz.h
        buf = (ctypes.c_uint8 * len(self._data)).from_buffer_copy(self._data)
        lib.ui_draw_image(x, y, w, h, ctypes.cast(buf, ctypes.c_void_p), len(self._data))
    
    def resizable_image(self, top: float, left: float, bottom: float, right: float) -> 'Image':
        """创建可拉伸图片（九宫格），简化实现返回自身"""
        return self
    
    def with_rendering_mode(self, mode: int) -> 'Image':
        """返回指定渲染模式的图片副本"""
        img = Image(self._data)
        img.rendering_mode = mode
        return img
    
    @property
    def rendering_mode(self) -> int:
        return getattr(self, '_rendering_mode', RENDERING_MODE_AUTOMATIC)
    
    @rendering_mode.setter
    def rendering_mode(self, value: int):
        self._rendering_mode = value
    
    @property
    def scale(self) -> float:
        return getattr(self, '_scale', 1.0)
    
    def crop(self, rect) -> 'Image':
        """Crop to (x, y, w, h) rectangle. Tries native bridge first, falls back to PIL."""
        x, y, w, h = float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])
        if not self._data:
            return Image(b'')
        lib = _init_lib()
        if lib and hasattr(lib, 'ui_image_crop'):
            import base64
            b64_in = base64.b64encode(self._data).decode('ascii')
            result_ptr = lib.ui_image_crop(b64_in.encode('utf-8'), x, y, w, h)
            if result_ptr:
                try:
                    b64_out = ctypes.string_at(result_ptr).decode('utf-8')
                    lib.ui_free_string(result_ptr)
                    return Image(base64.b64decode(b64_out))
                except Exception:
                    lib.ui_free_string(result_ptr)
        try:
            from PIL import Image as PILImage
            img = PILImage.open(BytesIO(self._data))
            cropped = img.crop((int(x), int(y), int(x + w), int(y + h)))
            buf = BytesIO()
            cropped.save(buf, format='PNG')
            return Image(buf.getvalue())
        except Exception:
            return Image(b'')

    def clip_to_mask(self, mask: 'Image') -> 'Image':
        """Apply alpha mask. Falls back to identity if PIL is unavailable."""
        if not self._data or not mask._data:
            return self
        try:
            from PIL import Image as PILImage
            base = PILImage.open(BytesIO(self._data)).convert('RGBA')
            m = PILImage.open(BytesIO(mask._data)).convert('L').resize(base.size)
            base.putalpha(m)
            buf = BytesIO()
            base.save(buf, format='PNG')
            return Image(buf.getvalue())
        except Exception:
            return self

    def to_png(self) -> bytes:
        """导出为 PNG 字节"""
        return self._data if self._data else b''
    
    def to_jpeg(self, compression_quality: float = 0.9) -> bytes:
        """导出为 JPEG 字节"""
        if not self._data:
            return b''
        try:
            from PIL import Image as PILImage
            img = PILImage.open(BytesIO(self._data)).convert('RGB')
            buf = BytesIO()
            img.save(buf, format='JPEG', quality=int(compression_quality * 100))
            return buf.getvalue()
        except Exception:
            return b''
    
    def show(self):
        """展示图片（Quick Look），简化实现：保存到临时文件"""
        if not self._data:
            return
        try:
            import os
            import tempfile
            fd, path = tempfile.mkstemp(suffix='.png')
            os.write(fd, self._data)
            os.close(fd)
        except Exception:
            pass


# ==================== 全局绘图函数 ====================

_active_image_context = None
_active_image_context_image = None

def begin_image_context(width: float, height: float) -> None:
    """Start an image drawing context (Pythonista-compatible standalone function)."""
    global _active_image_context, _active_image_context_image
    lib = _init_lib()
    if lib:
        lib.ui_draw_begin_image_context(width, height)
    _active_image_context = (width, height)
    _active_image_context_image = None


def end_image_context() -> None:
    """End the current image drawing context."""
    global _active_image_context, _active_image_context_image
    if _active_image_context is not None:
        _active_image_context_image = Image.from_image_context()
    _active_image_context = None


def get_image_from_current_context() -> 'Image':
    """Capture the current drawing context as an Image.
    Call before end_image_context() to get the drawn image,
    or after end_image_context() to retrieve the last captured result."""
    global _active_image_context_image
    if _active_image_context is not None:
        img = Image.from_image_context()
        _active_image_context_image = img
        return img
    return _active_image_context_image or Image(b'')


def set_color(color) -> None:
    """设置当前绘图颜色"""
    lib = _init_lib()
    if not lib:
        return
    r, g, b, a = parse_color(color)
    lib.ui_draw_set_color(r, g, b, a)


def fill_rect(x: float, y: float, w: float, h: float) -> None:
    """填充矩形"""
    lib = _init_lib()
    if lib:
        lib.ui_draw_fill_rect(x, y, w, h)


def stroke_rect(x: float, y: float, w: float, h: float) -> None:
    """描边矩形"""
    lib = _init_lib()
    if lib:
        lib.ui_draw_stroke_rect(x, y, w, h)


def draw_string(text: str, rect=(0, 0, 0, 0), font=(' ', 17), color='black', alignment=ALIGN_LEFT, line_break_mode=LB_TRUNCATE_TAIL) -> None:
    """
    绘制字符串
    rect: (x, y, w, h) 元组
    """
    lib = _init_lib()
    if not lib:
        return
    r = rect if isinstance(rect, (tuple, list)) and len(rect) >= 4 else (0, 0, 0, 0)
    x, y, w, h = r[0], r[1], r[2], r[3]
    set_color(color)
    font_name, font_size = parse_font(font)
    lib.ui_draw_string(text.encode('utf-8'), x, y, w, h,
                       font_name.encode('utf-8'), font_size, int(alignment))


# ==================== CanvasView（画布视图）====================

class CanvasView(View):
    """
    画布视图，通过 render(draw_func) 自绘内容
    兼容 Pythonista 的 ui 画布用法

    示例:
        cv = ui.CanvasView(frame=(0, 0, 200, 200))
        def draw():
            ui.set_color('red')
            ui.fill_rect(10, 10, 80, 80)
            ui.set_color('blue')
            p = ui.Path.rect(100, 100, 50, 50)
            p.fill()
        cv.render(draw)
    """

    def __init__(self, frame=None, **kwargs):
        lib = _init_lib()
        if not lib:
            raise RuntimeError("无法初始化UI库")

        view_id_ptr = lib.ui_create_view()
        if not view_id_ptr:
            raise RuntimeError("创建视图失败")

        self._view_id = ctypes.string_at(view_id_ptr).decode('utf-8')
        lib.ui_free_string(view_id_ptr)

        self._subviews = []
        self._callbacks = {}
        self._image_view = ImageView()
        self.add_subview(self._image_view)

        if frame:
            self.frame = frame

        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)

    def render(self, draw_func: Callable[[], None]) -> None:
        """在离屏上下文执行 draw_func，并将结果显示到画布"""
        w, h = self.frame[2], self.frame[3]
        if w <= 0 or h <= 0:
            return
        with ImageContext(w, h) as ctx:
            if ctx is None:
                return
            try:
                draw_func()
            except Exception as e:
                print(f"❌ [CanvasView.render] 绘制异常: {e}")
                return
            img = ctx.get_image()
            if img and img._data:
                self._image_view.frame = (0, 0, w, h)
                self._image_view.image = img


# ==================== 全局函数 ====================

def get_screen_size() -> Tuple[float, float]:
    """获取屏幕尺寸"""
    lib = _init_lib()
    if not lib:
        return (0, 0)
    size_array = (ctypes.c_double * 2)()
    lib.ui_get_screen_size(size_array)
    return (size_array[0], size_array[1])


def get_window_size() -> Size:
    """获取窗口尺寸（同 get_screen_size）"""
    w, h = get_screen_size()
    return Size(w, h)


def get_keyboard_frame() -> Tuple[float, float, float, float]:
    """获取键盘在屏幕上的 frame (x, y, width, height)；未显示时为 (0, 0, 0, 0)（Pythonista 兼容）"""
    lib = _init_lib()
    if not lib or not hasattr(lib, 'ui_get_keyboard_frame') or not lib.ui_get_keyboard_frame:
        return (0.0, 0.0, 0.0, 0.0)
    out = (ctypes.c_double * 4)()
    lib.ui_get_keyboard_frame(out)
    return (float(out[0]), float(out[1]), float(out[2]), float(out[3]))


def get_ui_style() -> str:
    """获取当前 UI 风格：'light' 或 'dark'（Pythonista 兼容）"""
    lib = _init_lib()
    if not lib or not hasattr(lib, 'ui_get_ui_style') or not lib.ui_get_ui_style:
        return 'light'
    ptr = lib.ui_get_ui_style()
    if not ptr:
        return 'light'
    try:
        s = ctypes.string_at(ptr).decode('utf-8')
        return s
    finally:
        lib.ui_free_string(ptr)


def measure_string(text: str, max_width: float = 0, font=(' ', 12), alignment=ALIGN_LEFT, line_break_mode=LB_WORD_WRAP) -> Tuple[float, float]:
    """测量字符串尺寸，返回 (width, height)"""
    lib = _init_lib()
    if not lib:
        return (0.0, 0.0)
    font_name, font_size = parse_font(font)
    w, h = ctypes.c_double(), ctypes.c_double()
    lib.ui_measure_string(
        text.encode('utf-8'), max_width,
        font_name.encode('utf-8'), font_size,
        ctypes.byref(w), ctypes.byref(h)
    )
    return (float(w.value), float(h.value))


# 用于 cancel_delays() 的活跃定时器列表
_delay_timers: list = []


def delay(seconds: float, func: Callable) -> None:
    """延迟 seconds 秒后执行 func（Pythonista 兼容）。可用 cancel_delays() 取消未执行的 delay。"""
    import threading
    def _wrapped():
        try:
            func()
        except Exception as e:
            print(f"⚠️ [ui.delay] 回调异常: {e}")
        finally:
            try:
                _delay_timers.remove(timer)
            except ValueError:
                pass
    timer = threading.Timer(seconds, _wrapped)
    timer.daemon = True
    _delay_timers.append(timer)
    timer.start()


def cancel_delays() -> None:
    """取消所有通过 delay() 调度且尚未执行的回调（Pythonista 兼容）"""
    global _delay_timers
    for t in _delay_timers[:]:
        try:
            t.cancel()
        except Exception:
            pass
    _delay_timers.clear()


def in_background(fn: Callable) -> Callable:
    """装饰器：在后台线程执行函数"""
    def wrapper(*args, **kwargs):
        import threading
        def _run():
            try:
                fn(*args, **kwargs)
            except Exception as e:
                print(f"⚠️ [ui.in_background] 异常: {e}")
        threading.Thread(target=_run, daemon=True).start()
    return wrapper


def animate(animation: Callable, duration: float = 0.25, delay_sec: float = 0.0, completion: Optional[Callable] = None) -> None:
    """
    执行动画。使用 Swift UIView.animate 调度，在延迟后执行 animation 回调，duration 秒后执行 completion。
    注意：animation 回调异步执行，视图属性变化会立即生效，不会参与 UIKit 过渡动画。
    """
    lib = _init_lib()
    if lib and hasattr(lib, 'ui_animate') and lib.ui_animate:
        anim_id = str(uuid.uuid4())
        compl_id = str(uuid.uuid4()) if completion else ''
        _callbacks[anim_id] = _safe_animate_wrapper(animation)
        if completion:
            _callbacks[compl_id] = _safe_completion_wrapper(completion)
        anim_id_b = anim_id.encode('utf-8')
        compl_id_b = compl_id.encode('utf-8') if compl_id else None
        lib.ui_animate(
            ctypes.c_double(duration),
            ctypes.c_double(delay_sec),
            anim_id_b,
            compl_id_b,
        )
        # 动画结束后清理回调（Swift 侧 completion 触发后，Python 无法立即知道，保留短暂时间）
        def _cleanup():
            import time
            time.sleep(duration + delay_sec + 0.5)
            _callbacks.pop(anim_id, None)
            if compl_id:
                _callbacks.pop(compl_id, None)
        import threading
        threading.Thread(target=_cleanup, daemon=True).start()
    else:
        import threading
        def _run():
            import time
            if delay_sec > 0:
                time.sleep(delay_sec)
            try:
                animation()
            except Exception as e:
                print(f"⚠️ [ui.animate] 动画块异常: {e}")
            if duration > 0:
                time.sleep(duration)
            if completion:
                try:
                    completion()
                except Exception as e:
                    print(f"⚠️ [ui.animate] 完成回调异常: {e}")
        threading.Thread(target=_run, daemon=True).start()


def _safe_animate_wrapper(fn: Callable) -> Callable:
    def _wrapped():
        try:
            fn()
        except Exception as e:
            print(f"⚠️ [ui.animate] 动画块异常: {e}")
    return _wrapped


def _safe_completion_wrapper(fn: Callable) -> Callable:
    def _wrapped():
        try:
            fn()
        except Exception as e:
            print(f"⚠️ [ui.animate] 完成回调异常: {e}")
    return _wrapped


def convert_point(point=(0, 0), from_view=None, to_view=None) -> Point:
    """坐标转换。from_view/to_view 为 None 表示窗口坐标系"""
    pt = point if isinstance(point, (tuple, list)) and len(point) >= 2 else (0, 0)
    px = float(pt[0]) if len(pt) > 0 else 0
    py = float(pt[1]) if len(pt) > 1 else px
    lib = _init_lib()
    if not lib or not hasattr(lib, 'ui_convert_point'):
        return Point(px, py)
    from_id = from_view._view_id.encode('utf-8') if from_view and hasattr(from_view, '_view_id') else None
    to_id = to_view._view_id.encode('utf-8') if to_view and hasattr(to_view, '_view_id') else None
    arr = (ctypes.c_double * 2)()
    lib.ui_convert_point(px, py, from_id, to_id, arr)
    return Point(float(arr[0]), float(arr[1]))


def convert_rect(rect=(0, 0, 0, 0), from_view=None, to_view=None) -> Rect:
    """矩形坐标转换"""
    lib = _init_lib()
    r = Rect(*rect) if hasattr(rect, '__len__') and len(rect) >= 4 else Rect(rect)
    if not lib or not hasattr(lib, 'ui_convert_rect'):
        return r
    x, y, w, h = r.x, r.y, r.w, r.h
    from_id = from_view._view_id.encode('utf-8') if from_view and hasattr(from_view, '_view_id') else None
    to_id = to_view._view_id.encode('utf-8') if to_view and hasattr(to_view, '_view_id') else None
    arr = (ctypes.c_double * 4)()
    lib.ui_convert_rect(x, y, w, h, from_id, to_id, arr)
    return Rect(float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3]))


def set_blend_mode(mode: int) -> None:
    """设置绘图混合模式 (BLEND_* 常量)"""
    lib = _init_lib()
    if hasattr(lib, 'ui_draw_set_blend_mode') and lib:
        lib.ui_draw_set_blend_mode(mode)


def set_shadow(color, offset_x: float, offset_y: float, blur_radius: float) -> None:
    """设置阴影。color 为 None 时清除阴影"""
    lib = _init_lib()
    if not lib or not hasattr(lib, 'ui_draw_set_shadow'):
        return
    if color is None:
        r, g, b, a = 0.0, 0.0, 0.0, 0.0
    else:
        r, g, b, a = parse_color(color)
    lib.ui_draw_set_shadow(r, g, b, a, offset_x, offset_y, blur_radius)


class autoreleasepool:
    """autoreleasepool 上下文（Python 中为 no-op）"""
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def _parse_pyui_rect(s: str) -> Tuple[float, float, float, float]:
    """解析 {{x,y},{w,h}} 格式的 frame"""
    import re
    m = re.match(r'\s*\{\{\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\}\s*,\s*\{\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\}\s*\}\s*', str(s or ''))
    if m:
        return (float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4)))
    return (0, 0, 100, 100)


def _view_from_dict(d: dict, bindings=None) -> View:
    """从 pyui 字典构建 View"""
    bindings = bindings or {}
    cls = View
    props = {}
    # 常见格式: {"UIView": {"frame": "{{0,0},{320,400}}", "subviews": [...]}}
    type_keys = [
        ('UIView', 'View'), ('UIButton', 'Button'), ('UILabel', 'Label'),
        ('UITextField', 'TextField'), ('UITextView', 'TextView'),
        ('UIImageView', 'ImageView'), ('UISwitch', 'Switch'),
        ('UIScrollView', 'ScrollView'),
    ]
    for uk, pk in type_keys:
        if uk in d or pk in d:
            raw = d.get(uk) or d.get(pk)
            if isinstance(raw, dict):
                props = dict(raw)
            if uk in ('UIButton', 'Button'): cls = Button
            elif uk in ('UILabel', 'Label'): cls = Label
            elif uk in ('UITextField', 'TextField'): cls = TextField
            elif uk in ('UITextView', 'TextView'): cls = TextView
            elif uk in ('UIImageView', 'ImageView'): cls = ImageView
            elif uk in ('UISwitch', 'Switch'): cls = Switch
            elif uk in ('UIScrollView', 'ScrollView'): cls = ScrollView
            else: cls = View
            break
    if not props and 'frame' in d:
        props = dict(d)
    
    frame = _parse_pyui_rect(props.get('frame', ''))
    
    # 构建视图
    if cls is Button:
        v = Button(frame=frame, title=props.get('title', ''))
    elif cls is Label:
        v = Label(frame=frame, text=props.get('text', ''))
    elif cls is TextField:
        v = TextField(frame=frame, text=props.get('text', ''), placeholder=props.get('placeholder', ''))
    elif cls is TextView:
        v = TextView(frame=frame, text=props.get('text', ''))
    elif cls is ImageView:
        v = ImageView(frame=frame)
    elif cls is Switch:
        v = Switch(frame=frame, value=bool(props.get('value', False)))
    elif cls is ScrollView:
        v = ScrollView(frame=frame)
    else:
        v = View(frame=frame)
    
    # 应用属性
    if props.get('name'):
        v.name = str(props['name'])
    if props.get('background_color') is not None:
        v.background_color = props['background_color']
    if props.get('bg_color') is not None:
        v.bg_color = props['bg_color']
    
    # 绑定 action
    if props.get('action') and isinstance(props['action'], str) and props['action'] in bindings:
        act = bindings[props['action']]
        if hasattr(v, 'action') and callable(act):
            v.action = act
    
    # 子视图
    sub = props.get('subviews', [])
    if isinstance(sub, list):
        for item in sub:
            if isinstance(item, dict):
                sv = _view_from_dict(item, bindings)
                v.add_subview(sv)
    
    return v


def load_view(name=None, bindings=None, stackframe=None, verbose: bool = True) -> View:
    """
    加载 .pyui 文件。
    name: 文件名（不含扩展名会自动加 .pyui）
    bindings: 名称到可调用对象的映射，用于绑定 action 等
    """
    import os
    bindings = bindings or {}
    if name is None:
        import inspect
        f = (stackframe or inspect.currentframe())
        if f and f.f_back:
            # 调用者脚本路径
            frame = f.f_back
            if hasattr(frame, 'f_code') and hasattr(frame.f_code, 'co_filename'):
                base = frame.f_code.co_filename
                name = os.path.splitext(base)[0]
    if not name:
        return View()
    path = name
    if not path.endswith('.pyui') and not path.endswith('.json'):
        path = path + '.pyui'
    if not os.path.isabs(path):
        for base in (os.getcwd(), os.path.expanduser('~')):
            p = os.path.join(base, path)
            if os.path.isfile(p):
                path = p
                break
    if not os.path.isfile(path):
        if verbose:
            print(f"⚠️ [ui.load_view] 文件不存在: {path}")
        return View()
    data = None
    try:
        import json
        with open(path, 'r', encoding='utf-8') as f:
            raw = f.read()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            pass
        if data is None:
            try:
                import plistlib
                with open(path, 'rb') as f:
                    data = plistlib.load(f)
            except Exception:
                pass
        if data is not None:
            if isinstance(data, dict):
                return _view_from_dict(data, bindings)
            if isinstance(data, list) and data:
                return _view_from_dict(data[0], bindings)
    except Exception as e:
        if verbose:
            print(f"⚠️ [ui.load_view] 解析失败: {e}")
    return View()


def load_view_str(json_str: str, bindings=None, stackframe=None, verbose: bool = True) -> View:
    """从 JSON 字符串加载视图"""
    import json
    bindings = bindings or {}
    try:
        data = json.loads(json_str)
        if isinstance(data, dict):
            return _view_from_dict(data, bindings)
        if isinstance(data, list) and data:
            return _view_from_dict(data[0], bindings)
    except Exception as e:
        if verbose:
            print(f"⚠️ [ui.load_view_str] 解析失败: {e}")
    return View()


# ==================== 视图注册表（用于 touch/draw 回调）====================

_view_registry = {}  # view_id -> weakref to View


def _register_view(view_id: str, view: 'View') -> None:
    """注册视图，用于 touch_began/moved/ended 和 draw 回调"""
    import weakref
    _view_registry[view_id] = weakref.ref(view)


def _unregister_view(view_id: str) -> None:
    """取消注册"""
    _view_registry.pop(view_id, None)


def _handle_touch(view_id: str, phase: str, x: float, y: float, prev_x: float, prev_y: float) -> None:
    """处理从 Swift 转发的触摸事件，调用 View 的 touch_began/moved/ended"""
    ref = _view_registry.get(view_id)
    if not ref:
        return
    view = ref()
    if not view:
        _unregister_view(view_id)
        return
    touch = Touch(location=(x, y), prev_location=(prev_x, prev_y), phase=phase)
    try:
        if phase == 'began' and hasattr(view, 'touch_began'):
            view.touch_began(touch)
        elif phase == 'moved' and hasattr(view, 'touch_moved'):
            view.touch_moved(touch)
        elif phase in ('ended', 'cancelled') and hasattr(view, 'touch_ended'):
            view.touch_ended(touch)
    except Exception as e:
        print(f"❌ [ui] touch 回调异常: {e}")


def _handle_draw(view_id: str) -> None:
    """处理从 Swift 触发的 draw 回调，调用 View 的 draw()"""
    ref = _view_registry.get(view_id)
    if not ref:
        return
    view = ref()
    if not view:
        _unregister_view(view_id)
        return
    try:
        if hasattr(view, 'draw'):
            view.draw()
    except Exception as e:
        print(f"❌ [ui] draw 回调异常: {e}")


def _handle_layout(view_id: str) -> None:
    """处理从 Swift 触发的 layout 回调，调用 View 的 layout()"""
    ref = _view_registry.get(view_id)
    if not ref:
        return
    view = ref()
    if not view:
        _unregister_view(view_id)
        return
    try:
        if hasattr(view, 'layout') and callable(getattr(view, 'layout')):
            view.layout()
    except Exception as e:
        print(f"❌ [ui] layout 回调异常: {e}")


def _handle_will_close(view_id: str) -> None:
    """处理从 Swift 触发的 will_close 回调，调用 View 的 will_close()"""
    ref = _view_registry.get(view_id)
    if not ref:
        return
    view = ref()
    if not view:
        _unregister_view(view_id)
        return
    try:
        if hasattr(view, 'will_close') and callable(getattr(view, 'will_close')):
            view.will_close()
    except Exception as e:
        print(f"❌ [ui] will_close 回调异常: {e}")


def _handle_gesture(view_id: str, callback_id: str, state: int, location_x: float, location_y: float,
                    translation_x: float, translation_y: float, scale: float, direction: int) -> None:
    """处理从 Swift 转发的手势识别器 action，调用注册的 action(sender)"""
    if callback_id not in _callbacks:
        return
    ref = _view_registry.get(view_id)
    view = ref() if ref else None
    sender = GestureSender(
        view=view,
        state=state,
        location=(location_x, location_y),
        translation=(translation_x, translation_y),
        scale=scale,
        direction=direction,
    )
    try:
        _callbacks[callback_id](sender)
    except Exception as e:
        print(f"❌ [ui] 手势回调异常: {e}")


# ==================== 全局函数 ====================

def close_all(animated: bool = False) -> None:
    """关闭所有已展示的 UI 界面（Pythonista 兼容）"""
    lib = _init_lib()
    if lib and hasattr(lib, 'ui_close_all') and lib.ui_close_all:
        lib.ui_close_all(1 if animated else 0)


def dump_view(view: 'View', indent: int = 0) -> None:
    """调试输出视图树（Pythonista 兼容）"""
    prefix = '  ' * indent
    name = getattr(view, 'name', None) or ''
    cls = type(view).__name__
    frame = getattr(view, 'frame', (0, 0, 0, 0))
    info = f"{prefix}<{cls}"
    if name:
        info += f' name="{name}"'
    if hasattr(frame, '__getitem__') and len(frame) >= 4:
        info += f' frame=({frame[0]},{frame[1]},{frame[2]},{frame[3]})'
    info += '>'
    print(info)
    for sv in getattr(view, 'subviews', ()):
        dump_view(sv, indent + 1)


# ==================== 处理Swift回调 ====================

def _handle_ui_callback(view_id, event, callback_id):
    """处理从Swift发来的回调事件"""
    if callback_id in _callbacks:
        try:
            _callbacks[callback_id]()
        except Exception as e:
            print(f"❌ [ui] 回调执行错误: {e}")


# ==================== 导出API ====================

__all__ = [
    'View', 'Button', 'Label', 'TextField', 'TextView', 'ImageView', 'Switch',
    'Slider', 'SegmentedControl', 'DatePicker', 'ScrollView', 'CanvasView',
    'ActivityIndicator', 'TableView', 'WebView', 'NavigationView', 'ButtonItem',
    'ProgressView', 'Stepper',
    'ListDataSource', 'TableViewCell',
    'GestureRecognizer',
    'TapGestureRecognizer', 'PanGestureRecognizer', 'PinchGestureRecognizer',
    'SwipeGestureRecognizer', 'LongPressGestureRecognizer', 'GestureSender',
    'Color', 'Font', 'Path', 'GState', 'ImageContext', 'Image',
    'Point', 'Size', 'Rect', 'Transform', 'Touch',
    'parse_color', 'parse_font',
    'set_color', 'fill_rect', 'stroke_rect', 'draw_string',
    'begin_image_context', 'end_image_context', 'get_image_from_current_context',
    'ALIGN_LEFT', 'ALIGN_CENTER', 'ALIGN_RIGHT', 'ALIGN_JUSTIFIED', 'ALIGN_NATURAL',
    'LB_WORD_WRAP', 'LB_CHAR_WRAP', 'LB_CLIP', 'LB_TRUNCATE_HEAD', 'LB_TRUNCATE_TAIL', 'LB_TRUNCATE_MIDDLE',
    'KEYBOARD_DEFAULT', 'KEYBOARD_ASCII', 'KEYBOARD_NUMBERS', 'KEYBOARD_URL',
    'KEYBOARD_NUMBER_PAD', 'KEYBOARD_PHONE_PAD', 'KEYBOARD_NAME_PHONE_PAD',
    'KEYBOARD_EMAIL', 'KEYBOARD_DECIMAL_PAD', 'KEYBOARD_TWITTER', 'KEYBOARD_WEB_SEARCH',
    'BLEND_NORMAL', 'BLEND_MULTIPLY', 'BLEND_SCREEN', 'BLEND_OVERLAY',
    'BLEND_DARKEN', 'BLEND_LIGHTEN', 'BLEND_COLOR_DODGE', 'BLEND_COLOR_BURN',
    'BLEND_SOFT_LIGHT', 'BLEND_HARD_LIGHT', 'BLEND_DIFFERENCE', 'BLEND_EXCLUSION',
    'BLEND_HUE', 'BLEND_SATURATION', 'BLEND_COLOR', 'BLEND_LUMINOSITY',
    'BLEND_CLEAR', 'BLEND_COPY', 'BLEND_SOURCE_IN', 'BLEND_SOURCE_OUT',
    'BLEND_SOURCE_ATOP', 'BLEND_DESTINATION_OVER', 'BLEND_DESTINATION_IN',
    'BLEND_DESTINATION_OUT', 'BLEND_DESTINATION_ATOP', 'BLEND_XOR',
    'BLEND_PLUS_DARKER', 'BLEND_PLUS_LIGHTER',
    'RENDERING_MODE_AUTOMATIC', 'RENDERING_MODE_ORIGINAL', 'RENDERING_MODE_TEMPLATE',
    'LINE_CAP_BUTT', 'LINE_CAP_ROUND', 'LINE_CAP_SQUARE',
    'LINE_JOIN_MITER', 'LINE_JOIN_ROUND', 'LINE_JOIN_BEVEL',
    'CONTENT_SCALE_ASPECT_FIT', 'CONTENT_SCALE_ASPECT_FILL', 'CONTENT_SCALE_TO_FILL',
    'CONTENT_REDRAW',
    'CONTENT_CENTER', 'CONTENT_TOP', 'CONTENT_BOTTOM', 'CONTENT_LEFT', 'CONTENT_RIGHT',
    'CONTENT_TOP_LEFT', 'CONTENT_TOP_RIGHT', 'CONTENT_BOTTOM_LEFT', 'CONTENT_BOTTOM_RIGHT',
    'DATE_PICKER_MODE_TIME', 'DATE_PICKER_MODE_DATE', 'DATE_PICKER_MODE_DATE_AND_TIME', 'DATE_PICKER_MODE_COUNTDOWN',
    'ACTIVITY_INDICATOR_STYLE_GRAY', 'ACTIVITY_INDICATOR_STYLE_WHITE', 'ACTIVITY_INDICATOR_STYLE_WHITE_LARGE',
    'get_screen_size', 'get_window_size', 'get_keyboard_frame', 'get_ui_style', 'load_view', 'load_view_str', 'close_all', 'dump_view',
    'animate', 'delay', 'cancel_delays', 'in_background', 'convert_point', 'convert_rect', 'measure_string',
    'set_blend_mode', 'set_shadow', 'autoreleasepool',
]


if __name__ == '__main__':
    print("=" * 60)
    print("🎨 ui模块 - Pythonista兼容UI组件")
    print("=" * 60)
    print(f"\n✅ 导入成功")
    print(f"\n📦 可用组件: {len(__all__)} 个")
    print(f"   - 核心视图: View, Button, Label, TextField, ImageView, Switch")
    print(f"   - 控件: Slider, SegmentedControl, DatePicker")
    print(f"   - 辅助类: Color, Font")
    print(f"   - 工具函数: get_screen_size, load_view")
    print(f"\n📺 屏幕尺寸: {get_screen_size()}")
    print("=" * 60)
