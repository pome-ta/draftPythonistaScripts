#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scene.py - Pythonista-compatible Scene module (2D games and animations)

与 UI 模块同架构：ctypes 调用 scene_* C 函数，Swift SceneBridge 用 SpriteKit 实现。
支持 run(Scene)、Classic draw()、Node/SpriteNode/Action（后续扩展）。
"""

import ctypes
import uuid
from typing import Tuple, Optional, Any, List, Sequence

__all__ = [
    # 核心类
    'Scene', 'Node', 'SpriteNode', 'LabelNode', 'ShapeNode', 'EffectNode', 'EmitterNode',
    'Action', 'Texture', 'Shader', 'SceneView',
    'Touch', 'Vector2', 'Vector3', 'Size', 'Rect', 'Point', 'EdgeInsets',
    'PhysicsBody', 'PhysicsWorld', 'Contact',
    'PinJoint', 'SpringJoint', 'RopeJoint',
    # 模块级函数
    'run', 'get_screen_size', 'get_screen_scale', 'gravity', 'play_effect',
    'get_image_path', 'get_controllers', 'get_safe_area_insets',
    # scene_drawing 绘图函数（通过 __getattr__ 延迟导入）
    'background', 'fill', 'no_fill', 'stroke', 'no_stroke', 'stroke_weight',
    'tint', 'no_tint', 'rect', 'ellipse', 'line', 'image', 'text',
    'translate', 'rotate', 'scale', 'push_matrix', 'pop_matrix',
    'blend_mode', 'use_shader', 'load_image', 'load_image_file', 'load_pil_image',
    'render_text', 'unload_image', 'image_quad', 'triangle_strip',
    # 常量
    'BLEND_NORMAL', 'BLEND_ADD', 'BLEND_MULTIPLY',
    'DEFAULT_ORIENTATION', 'PORTRAIT', 'LANDSCAPE',
    'TIMING_LINEAR', 'TIMING_EASE_IN', 'TIMING_EASE_IN_2',
    'TIMING_EASE_OUT', 'TIMING_EASE_OUT_2', 'TIMING_EASE_IN_OUT',
    'TIMING_SINODIAL',
    'TIMING_EASE_BACK_IN', 'TIMING_EASE_BACK_OUT', 'TIMING_EASE_BACK_IN_OUT',
    'TIMING_ELASTIC_IN', 'TIMING_ELASTIC_OUT', 'TIMING_ELASTIC_IN_OUT',
    'TIMING_BOUNCE_IN', 'TIMING_BOUNCE_OUT', 'TIMING_BOUNCE_IN_OUT',
    'FILTERING_LINEAR', 'FILTERING_NEAREST',
]

# ==================== 初始化 ctypes 库 ====================

_lib = None
_scene_registry = {}  # sceneCallbackID -> Scene instance
_node_registry = {}   # nodeID -> Node instance
_callbacks = {}       # closeCallbackID -> callable
# 当前 run() 的 scene，供 setup 回调在「与脚本不同上下文」时仍能找到（如回调在别处执行）
_current_run_scene_id: Optional[str] = None
_current_run_scene: Optional['Scene'] = None


def _init_lib():
    global _lib
    if _lib is not None:
        return _lib
    try:
        _lib = ctypes.CDLL(None)
        # scene_run
        _lib.scene_run.restype = None
        _lib.scene_run.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_char_p]
        # scene_run_main (Scene 主线程模式入口)
        _lib.scene_run_main.restype = None
        _lib.scene_run_main.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_char_p]
        # scene_drawing
        _lib.scene_draw_background.restype = None
        _lib.scene_draw_background.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_fill.restype = None
        _lib.scene_draw_fill.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_stroke.restype = None
        _lib.scene_draw_stroke.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_stroke_weight.restype = None
        _lib.scene_draw_stroke_weight.argtypes = [ctypes.c_double]
        _lib.scene_draw_tint.restype = None
        _lib.scene_draw_tint.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_no_fill.restype = None
        _lib.scene_draw_no_fill.argtypes = []
        _lib.scene_draw_no_stroke.restype = None
        _lib.scene_draw_no_stroke.argtypes = []
        _lib.scene_draw_no_tint.restype = None
        _lib.scene_draw_no_tint.argtypes = []
        _lib.scene_draw_rect.restype = None
        _lib.scene_draw_rect.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_ellipse.restype = None
        _lib.scene_draw_ellipse.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_line.restype = None
        _lib.scene_draw_line.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_translate.restype = None
        _lib.scene_draw_translate.argtypes = [ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_rotate.restype = None
        _lib.scene_draw_rotate.argtypes = [ctypes.c_double]
        _lib.scene_draw_scale.restype = None
        _lib.scene_draw_scale.argtypes = [ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_push_matrix.restype = None
        _lib.scene_draw_push_matrix.argtypes = []
        _lib.scene_draw_pop_matrix.restype = None
        _lib.scene_draw_pop_matrix.argtypes = []
        _lib.scene_draw_image.restype = None
        _lib.scene_draw_image.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                                          ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_draw_text.restype = None
        _lib.scene_draw_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        # scene_get_screen_size / scale / gravity
        _lib.scene_get_screen_size.restype = None
        _lib.scene_get_screen_size.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_get_screen_scale.restype = ctypes.c_double
        _lib.scene_get_screen_scale.argtypes = []
        _lib.scene_gravity.restype = None
        _lib.scene_gravity.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_free_string.restype = None
        _lib.scene_free_string.argtypes = [ctypes.POINTER(ctypes.c_char)]
        _lib.scene_notify_draw_finished.restype = None
        _lib.scene_notify_draw_finished.argtypes = []
        # Batch drawing
        _lib.scene_draw_batch_ellipses.restype = None
        _lib.scene_draw_batch_ellipses.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_int32]
        _lib.scene_draw_batch_rects.restype = None
        _lib.scene_draw_batch_rects.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_int32]
        try:
            _lib.scene_get_safe_area_insets.restype = None
            _lib.scene_get_safe_area_insets.argtypes = [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
            ]
        except (AttributeError, OSError):
            pass
        # Action: sequence / group / repeat / wait；Node: remove_action / remove_all_actions
        _lib.scene_action_sequence.restype = ctypes.c_void_p
        _lib.scene_action_sequence.argtypes = [ctypes.c_char_p]
        _lib.scene_action_group.restype = ctypes.c_void_p
        _lib.scene_action_group.argtypes = [ctypes.c_char_p]
        _lib.scene_action_repeat.restype = ctypes.c_void_p
        _lib.scene_action_repeat.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_action_wait.restype = ctypes.c_void_p
        _lib.scene_action_wait.argtypes = [ctypes.c_double]
        _lib.scene_node_remove_action.restype = None
        _lib.scene_node_remove_action.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_node_remove_all_actions.restype = None
        _lib.scene_node_remove_all_actions.argtypes = [ctypes.c_char_p]
        _lib.scene_action_remove.restype = ctypes.c_void_p
        _lib.scene_action_remove.argtypes = []
        _lib.scene_node_get_frame.restype = None
        _lib.scene_node_get_frame.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_get_bbox.restype = None
        _lib.scene_node_get_bbox.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_action_rotate_to.restype = ctypes.c_void_p
        _lib.scene_action_rotate_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_rotate_by.restype = ctypes.c_void_p
        _lib.scene_action_rotate_by.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_scale_to.restype = ctypes.c_void_p
        _lib.scene_action_scale_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_scale_by.restype = ctypes.c_void_p
        _lib.scene_action_scale_by.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_fade_to.restype = ctypes.c_void_p
        _lib.scene_action_fade_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_fade_by.restype = ctypes.c_void_p
        _lib.scene_action_fade_by.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_call.restype = ctypes.c_void_p
        _lib.scene_action_call.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_action_move_to.restype = ctypes.c_void_p
        _lib.scene_action_move_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_move_by.restype = ctypes.c_void_p
        _lib.scene_action_move_by.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_node_run_action.restype = None
        _lib.scene_node_run_action.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_present_modal_scene.restype = None
        _lib.scene_present_modal_scene.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_dismiss_modal_scene.restype = None
        _lib.scene_dismiss_modal_scene.argtypes = [ctypes.c_char_p]
        _lib.scene_create_scene_view.restype = ctypes.c_void_p
        _lib.scene_create_scene_view.argtypes = []
        _lib.scene_scene_view_set_scene.restype = None
        _lib.scene_scene_view_set_scene.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_scene_view_set_paused.restype = None
        _lib.scene_scene_view_set_paused.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_scene_view_set_frame_interval.restype = None
        _lib.scene_scene_view_set_frame_interval.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_get_image_path.restype = ctypes.c_void_p
        _lib.scene_get_image_path.argtypes = [ctypes.c_char_p]
        _lib.scene_node_set_anchor_point.restype = None
        _lib.scene_node_set_anchor_point.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_get_anchor_point.restype = None
        _lib.scene_node_get_anchor_point.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_set_blend_mode.restype = None
        _lib.scene_node_set_blend_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_create_label_node.restype = ctypes.c_void_p
        _lib.scene_create_label_node.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_set_label_text.restype = None
        _lib.scene_node_set_label_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_node_set_label_font.restype = None
        _lib.scene_node_set_label_font.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_set_label_alignment.restype = None
        _lib.scene_node_set_label_alignment.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32]
        _lib.scene_node_set_label_color.restype = None
        _lib.scene_node_set_label_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_set_position.restype = None
        _lib.scene_node_set_position.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_set_rotation.restype = None
        _lib.scene_node_set_rotation.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_get_rotation.restype = None
        _lib.scene_node_get_rotation.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_get_x_scale.restype = None
        _lib.scene_node_get_x_scale.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_get_y_scale.restype = None
        _lib.scene_node_get_y_scale.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_set_x_scale.restype = None
        _lib.scene_node_set_x_scale.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_set_y_scale.restype = None
        _lib.scene_node_set_y_scale.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_set_alpha.restype = None
        _lib.scene_node_set_alpha.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_set_z_position.restype = None
        _lib.scene_node_set_z_position.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_draw_load_image_file.restype = ctypes.c_void_p
        _lib.scene_draw_load_image_file.argtypes = [ctypes.c_char_p]
        _lib.scene_draw_render_text.restype = ctypes.c_void_p
        _lib.scene_draw_render_text.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_texture_create_from_image_base64.restype = ctypes.c_void_p
        _lib.scene_texture_create_from_image_base64.argtypes = [ctypes.c_char_p]
        _lib.scene_create_sprite_node.restype = ctypes.c_void_p
        _lib.scene_create_sprite_node.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # ShapeNode
        _lib.scene_create_shape_node.restype = ctypes.c_void_p
        _lib.scene_create_shape_node.argtypes = []
        _lib.scene_shape_node_set_rect_path.restype = None
        _lib.scene_shape_node_set_rect_path.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_shape_node_set_oval_path.restype = None
        _lib.scene_shape_node_set_oval_path.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_set_shape_fill_color.restype = None
        _lib.scene_node_set_shape_fill_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_set_shape_stroke_color.restype = None
        _lib.scene_node_set_shape_stroke_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Texture
        _lib.scene_texture_create_from_file.restype = ctypes.c_void_p
        _lib.scene_texture_create_from_file.argtypes = [ctypes.c_char_p]
        _lib.scene_texture_get_size.restype = None
        _lib.scene_texture_get_size.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_set_sprite_color.restype = None
        _lib.scene_node_set_sprite_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Physics
        _lib.scene_node_set_physics_body.restype = None
        _lib.scene_node_set_physics_body.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_set_physics_bitmask.restype = None
        _lib.scene_node_set_physics_bitmask.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
        _lib.scene_node_set_physics_property.restype = None
        _lib.scene_node_set_physics_property.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_double]
        _lib.scene_node_set_velocity.restype = None
        _lib.scene_node_set_velocity.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_get_velocity.restype = None
        _lib.scene_node_get_velocity.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_apply_impulse.restype = None
        _lib.scene_node_apply_impulse.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_apply_force.restype = None
        _lib.scene_node_apply_force.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_node_apply_force.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        # Particles
        _lib.scene_create_emitter_node.restype = ctypes.c_void_p
        _lib.scene_create_emitter_node.argtypes = [ctypes.c_char_p]
        _lib.scene_create_node.restype = ctypes.c_void_p
        _lib.scene_create_node.argtypes = []
        # Joints
        _lib.scene_joint_create_pin.restype = None
        _lib.scene_joint_create_pin.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        _lib.scene_joint_create_spring.restype = None
        _lib.scene_joint_create_spring.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_joint_create_rope.restype = None
        _lib.scene_joint_create_rope.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_joint_create_rope.restype = None
        _lib.scene_joint_create_rope.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Shaders
        _lib.scene_node_set_shader.restype = None
        _lib.scene_node_set_shader.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_node_set_shader_uniform.restype = None
        _lib.scene_node_set_shader_uniform.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        # Physics World
        _lib.scene_set_gravity.restype = None
        _lib.scene_set_gravity.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        # Background Color
        _lib.scene_set_background_color.restype = None
        _lib.scene_set_background_color.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Node getters
        _lib.scene_node_get_alpha.restype = None
        _lib.scene_node_get_alpha.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_get_size.restype = None
        _lib.scene_node_get_size.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_set_size.restype = None
        _lib.scene_node_set_size.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        # ShapeNode line width
        _lib.scene_shape_node_set_line_width.restype = None
        _lib.scene_shape_node_set_line_width.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_shape_node_get_line_width.restype = None
        _lib.scene_shape_node_get_line_width.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        # SpriteNode texture setter
        _lib.scene_node_set_texture.restype = None
        _lib.scene_node_set_texture.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        # Angular velocity
        _lib.scene_node_get_angular_velocity.restype = None
        _lib.scene_node_get_angular_velocity.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_set_angular_velocity.restype = None
        _lib.scene_node_set_angular_velocity.argtypes = [ctypes.c_char_p, ctypes.c_double]
        # Remove all children
        _lib.scene_node_remove_all_children.restype = None
        _lib.scene_node_remove_all_children.argtypes = [ctypes.c_char_p]
        _lib.scene_scene_remove_all_children.restype = None
        _lib.scene_scene_remove_all_children.argtypes = [ctypes.c_char_p]
        # Texture subtexture
        _lib.scene_texture_subtexture.restype = ctypes.c_void_p
        _lib.scene_texture_subtexture.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Convert point
        _lib.scene_node_convert_point.restype = None
        _lib.scene_node_convert_point.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        # ShapeNode additional paths
        _lib.scene_shape_node_set_line_path.restype = None
        _lib.scene_shape_node_set_line_path.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        _lib.scene_shape_node_set_custom_path.restype = None
        _lib.scene_shape_node_set_custom_path.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        # Color blend factor
        _lib.scene_node_set_color_blend_factor.restype = None
        _lib.scene_node_set_color_blend_factor.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_get_color_blend_factor.restype = None
        _lib.scene_node_get_color_blend_factor.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        # Node speed
        _lib.scene_node_set_speed.restype = None
        _lib.scene_node_set_speed.argtypes = [ctypes.c_char_p, ctypes.c_double]
        _lib.scene_node_get_speed.restype = None
        _lib.scene_node_get_speed.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        # Node paused
        _lib.scene_node_set_paused.restype = None
        _lib.scene_node_set_paused.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_node_get_paused.restype = None
        _lib.scene_node_get_paused.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        # Action scale_x_to / scale_y_to
        _lib.scene_action_scale_x_to.restype = ctypes.c_void_p
        _lib.scene_action_scale_x_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        _lib.scene_action_scale_y_to.restype = ctypes.c_void_p
        _lib.scene_action_scale_y_to.argtypes = [ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        # Action call with duration (progress callback)
        _lib.scene_action_call_with_duration.restype = ctypes.c_void_p
        _lib.scene_action_call_with_duration.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double]
        # Action set_uniform (animated)
        _lib.scene_action_set_uniform.restype = ctypes.c_void_p
        _lib.scene_action_set_uniform.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_int32]
        # Texture filtering mode
        _lib.scene_texture_set_filtering_mode.restype = None
        _lib.scene_texture_set_filtering_mode.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        # Shader vec uniform
        _lib.scene_node_set_shader_uniform_vec.restype = None
        _lib.scene_node_set_shader_uniform_vec.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int32, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Shader texture uniform
        _lib.scene_node_set_shader_uniform_texture.restype = None
        _lib.scene_node_set_shader_uniform_texture.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        # Shader get uniform
        _lib.scene_node_get_shader_uniform.restype = ctypes.c_int32
        _lib.scene_node_get_shader_uniform.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_get_shader_uniform_vec.restype = ctypes.c_int32
        _lib.scene_node_get_shader_uniform_vec.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_double)]
        # SceneView anti_alias / shows_fps
        _lib.scene_scene_view_set_anti_alias.restype = None
        _lib.scene_scene_view_set_anti_alias.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        _lib.scene_scene_view_set_shows_fps.restype = None
        _lib.scene_scene_view_set_shows_fps.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        # Node render_to_texture
        _lib.scene_node_render_to_texture.restype = ctypes.c_void_p
        _lib.scene_node_render_to_texture.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]
        # Missing explicit bindings (previously worked via ctypes default but unsafe)
        _lib.scene_node_get_position.restype = None
        _lib.scene_node_get_position.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)]
        _lib.scene_node_add_child.restype = None
        _lib.scene_node_add_child.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        _lib.scene_node_remove_from_parent.restype = None
        _lib.scene_node_remove_from_parent.argtypes = [ctypes.c_char_p]
        # Configure run() view (anti_alias, show_fps)
        _lib.scene_run_configure_view.restype = None
        _lib.scene_run_configure_view.argtypes = [ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32]
    except Exception as e:
        raise RuntimeError(f"scene: 无法加载 C 桥: {e}") from e
    return _lib


def _parse_color_universal(color) -> Tuple[float, float, float, float]:
    """Parse any color format: string, tuple, float grayscale, or hex. Returns (r, g, b, a) in 0-1 range."""
    if isinstance(color, (int, float)) and not isinstance(color, bool):
        v = max(0.0, min(1.0, float(color)))
        return (v, v, v, 1.0)
    if isinstance(color, (tuple, list)):
        if len(color) >= 4:
            return (float(color[0]), float(color[1]), float(color[2]), float(color[3]))
        if len(color) >= 3:
            return (float(color[0]), float(color[1]), float(color[2]), 1.0)
        if len(color) >= 1:
            v = max(0.0, min(1.0, float(color[0])))
            return (v, v, v, 1.0)
        return (0.5, 0.5, 0.5, 1.0)
    if isinstance(color, str):
        try:
            import ui
            return ui.parse_color(color)
        except Exception:
            pass
        c = color.strip().lower()
        _NAMED = {
            'white': (1,1,1,1), 'black': (0,0,0,1), 'red': (1,0,0,1),
            'green': (0,1,0,1), 'blue': (0,0,1,1), 'yellow': (1,1,0,1),
            'orange': (1,0.5,0,1), 'cyan': (0,1,1,1), 'magenta': (1,0,1,1),
            'gray': (0.5,0.5,0.5,1), 'grey': (0.5,0.5,0.5,1),
            'clear': (0,0,0,0), 'brown': (0.6,0.3,0,1), 'purple': (0.5,0,0.5,1),
            'pink': (1,0.75,0.8,1), 'lightgray': (0.75,0.75,0.75,1),
            'darkgray': (0.25,0.25,0.25,1),
        }
        if c in _NAMED:
            return _NAMED[c]
        if c.startswith('#'):
            h = c[1:]
            if len(h) == 3:
                h = h[0]*2 + h[1]*2 + h[2]*2
            if len(h) == 6:
                h += 'ff'
            if len(h) == 8:
                return (int(h[0:2],16)/255, int(h[2:4],16)/255, int(h[4:6],16)/255, int(h[6:8],16)/255)
    return (0.5, 0.5, 0.5, 1.0)


# ==================== 几何类型（与 Pythonista 一致）====================

class Vector2:
    """Base for Point and Size. Supports +, -, *, / and sequence access."""
    __slots__ = ('x', 'y')

    def __init__(self, x: float, y: float):
        self.x = float(x)
        self.y = float(y)

    def __getitem__(self, i: int) -> float:
        return (self.x, self.y)[i]

    def __iter__(self):
        return iter((self.x, self.y))

    def __add__(self, other: 'Vector2') -> 'Vector2':
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Vector2(self.x + other[0], self.y + other[1])
        return Vector2(self.x + other.x, self.y + other.y)

    def __sub__(self, other: 'Vector2') -> 'Vector2':
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Vector2(self.x - other[0], self.y - other[1])
        return Vector2(self.x - other.x, self.y - other.y)

    def __mul__(self, other):
        if isinstance(other, (int, float)):
            return Vector2(self.x * other, self.y * other)
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Vector2(self.x * other[0], self.y * other[1])
        return Vector2(self.x * other.x, self.y * other.y)

    def __truediv__(self, other):
        if isinstance(other, (int, float)):
            return Vector2(self.x / other, self.y / other)
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Vector2(self.x / other[0], self.y / other[1])
        return Vector2(self.x / other.x, self.y / other.y)

    def __radd__(self, other):
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return type(self)(other[0] + self.x, other[1] + self.y)
        if isinstance(other, (int, float)):
            return type(self)(other + self.x, other + self.y)
        return NotImplemented

    def __rsub__(self, other):
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return type(self)(other[0] - self.x, other[1] - self.y)
        if isinstance(other, (int, float)):
            return type(self)(other - self.x, other - self.y)
        return NotImplemented

    def __rmul__(self, other):
        if isinstance(other, (int, float)):
            return type(self)(self.x * other, self.y * other)
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return type(self)(self.x * other[0], self.y * other[1])
        return NotImplemented

    def __iadd__(self, other):
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            self.x += other[0]; self.y += other[1]
        elif hasattr(other, 'x') and hasattr(other, 'y'):
            self.x += other.x; self.y += other.y
        return self

    def __isub__(self, other):
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            self.x -= other[0]; self.y -= other[1]
        elif hasattr(other, 'x') and hasattr(other, 'y'):
            self.x -= other.x; self.y -= other.y
        return self

    def __imul__(self, other):
        if isinstance(other, (int, float)):
            self.x *= other; self.y *= other
        elif isinstance(other, (tuple, list)) and len(other) >= 2:
            self.x *= other[0]; self.y *= other[1]
        elif hasattr(other, 'x') and hasattr(other, 'y'):
            self.x *= other.x; self.y *= other.y
        return self

    def __itruediv__(self, other):
        if isinstance(other, (int, float)):
            self.x /= other; self.y /= other
        elif isinstance(other, (tuple, list)) and len(other) >= 2:
            self.x /= other[0]; self.y /= other[1]
        elif hasattr(other, 'x') and hasattr(other, 'y'):
            self.x /= other.x; self.y /= other.y
        return self

    def __neg__(self):
        return type(self)(-self.x, -self.y)

    def __eq__(self, other):
        if isinstance(other, Vector2):
            return self.x == other.x and self.y == other.y
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return self.x == other[0] and self.y == other[1]
        return NotImplemented

    def __ne__(self, other):
        eq = self.__eq__(other)
        return not eq if eq is not NotImplemented else NotImplemented

    def __hash__(self):
        return hash((self.x, self.y))

    def __abs__(self) -> float:
        return (self.x * self.x + self.y * self.y) ** 0.5

    def __len__(self) -> int:
        return 2

    def __repr__(self):
        return f"Vector2({self.x}, {self.y})"

    def __bool__(self):
        return True


class EdgeInsets:
    """Edge insets (top, bottom, left, right) for safe area."""
    __slots__ = ('top', 'bottom', 'left', 'right')
    def __init__(self, top=0.0, bottom=0.0, left=0.0, right=0.0):
        self.top = float(top)
        self.bottom = float(bottom)
        self.left = float(left)
        self.right = float(right)
    def __repr__(self):
        return f'EdgeInsets(top={self.top}, bottom={self.bottom}, left={self.left}, right={self.right})'


class Vector3:
    """3D vector for gravity sensors etc."""
    __slots__ = ('x', 'y', 'z')
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)
    def __getitem__(self, i: int):
        return (self.x, self.y, self.z)[i]
    def __iter__(self):
        return iter((self.x, self.y, self.z))
    def __len__(self) -> int:
        return 3
    def __repr__(self):
        return f"Vector3({self.x}, {self.y}, {self.z})"


class Point(Vector2):
    """Position (x, y)."""
    def __add__(self, other):
        r = super().__add__(other)
        return Point(r.x, r.y) if isinstance(r, Vector2) else r
    def __sub__(self, other):
        r = super().__sub__(other)
        return Point(r.x, r.y) if isinstance(r, Vector2) else r
    def __mul__(self, other):
        r = super().__mul__(other)
        return Point(r.x, r.y) if isinstance(r, Vector2) else r
    def __truediv__(self, other):
        r = super().__truediv__(other)
        return Point(r.x, r.y) if isinstance(r, Vector2) else r
    def __repr__(self):
        return f"Point({self.x}, {self.y})"


class Size(Vector2):
    """Size (w, h). w/h as aliases for x/y."""
    __slots__ = ()

    @property
    def w(self) -> float:
        return self.x
    @w.setter
    def w(self, v: float):
        self.x = float(v)

    @property
    def h(self) -> float:
        return self.y
    @h.setter
    def h(self, v: float):
        self.y = float(v)

    def __add__(self, other):
        r = super().__add__(other)
        return Size(r.x, r.y) if isinstance(r, Vector2) else r
    def __sub__(self, other):
        r = super().__sub__(other)
        return Size(r.x, r.y) if isinstance(r, Vector2) else r
    def __mul__(self, other):
        r = super().__mul__(other)
        return Size(r.x, r.y) if isinstance(r, Vector2) else r
    def __truediv__(self, other):
        r = super().__truediv__(other)
        return Size(r.x, r.y) if isinstance(r, Vector2) else r
    def __repr__(self):
        return f"Size({self.x}, {self.y})"


class Rect:
    """Rect (x, y, w, h). Origin lower-left."""
    __slots__ = ('x', 'y', 'w', 'h')

    def __init__(self, x: float, y: float, w: float, h: float):
        self.x = float(x)
        self.y = float(y)
        self.w = float(w)
        self.h = float(h)

    @property
    def width(self) -> float:
        return self.w

    @property
    def height(self) -> float:
        return self.h

    @property
    def origin(self) -> Point:
        return Point(self.x, self.y)

    @property
    def size(self) -> Size:
        return Size(self.w, self.h)

    @property
    def min_x(self) -> float:
        return min(self.x, self.x + self.w)

    @property
    def max_x(self) -> float:
        return max(self.x, self.x + self.w)

    @property
    def min_y(self) -> float:
        return min(self.y, self.y + self.h)

    @property
    def max_y(self) -> float:
        return max(self.y, self.y + self.h)

    def center(self, p: Optional[Point] = None) -> Point:
        if p is None:
            return Point(self.x + self.w / 2, self.y + self.h / 2)
        self.x = p.x - self.w / 2
        self.y = p.y - self.h / 2
        return p

    def contains_point(self, p: Point) -> bool:
        return self.x <= p.x <= self.x + self.w and self.y <= p.y <= self.y + self.h

    def contains_rect(self, other: 'Rect') -> bool:
        return (self.contains_point(Point(other.x, other.y)) and
                self.contains_point(Point(other.x + other.w, other.y + other.h)))

    def intersects(self, other: 'Rect') -> bool:
        return not (self.x + self.w < other.x or other.x + other.w < self.x or
                    self.y + self.h < other.y or other.y + other.h < self.y)

    def intersection(self, other: 'Rect') -> 'Rect':
        x1 = max(self.x, other.x)
        y1 = max(self.y, other.y)
        x2 = min(self.x + self.w, other.x + other.w)
        y2 = min(self.y + self.h, other.y + other.h)
        if x2 <= x1 or y2 <= y1:
            return Rect(0, 0, 0, 0)
        return Rect(x1, y1, x2 - x1, y2 - y1)

    def union(self, other: 'Rect') -> 'Rect':
        """Return the smallest Rect that encloses both rectangles (Pythonista compatible)."""
        x = min(self.x, other.x)
        y = min(self.y, other.y)
        r = max(self.x + self.w, other.x + other.w)
        t = max(self.y + self.h, other.y + other.h)
        return Rect(x, y, r - x, t - y)

    def inset(self, top: float, left: float, bottom: Optional[float] = None, right: Optional[float] = None) -> 'Rect':
        """Return a rectangle adjusted by edge insets. bottom/right default to top/left (Pythonista compatible)."""
        if bottom is None:
            bottom = top
        if right is None:
            right = left
        return Rect(
            self.x + left,
            self.y + bottom,
            max(0, self.w - left - right),
            max(0, self.h - top - bottom)
        )

    def __getitem__(self, i: int) -> float:
        return (self.x, self.y, self.w, self.h)[i]

    def __iter__(self):
        return iter((self.x, self.y, self.w, self.h))

    def translate(self, x: float, y: float) -> 'Rect':
        """Return a rectangle translated by (x, y)."""
        return Rect(self.x + x, self.y + y, self.w, self.h)

    def __contains__(self, point: Any) -> bool:
        if hasattr(point, 'x') and hasattr(point, 'y'):
            return self.x <= point.x <= self.x + self.w and self.y <= point.y <= self.y + self.h
        if isinstance(point, (tuple, list)) and len(point) >= 2:
            return self.x <= point[0] <= self.x + self.w and self.y <= point[1] <= self.y + self.h
        return False

    def __repr__(self):
        return f"Rect({self.x}, {self.y}, {self.w}, {self.h})"

    def __len__(self) -> int:
        return 4

    def __eq__(self, other):
        if isinstance(other, Rect):
            return self.x == other.x and self.y == other.y and self.w == other.w and self.h == other.h
        if isinstance(other, (tuple, list)) and len(other) >= 4:
            return self.x == other[0] and self.y == other[1] and self.w == other[2] and self.h == other[3]
        return NotImplemented

    def __hash__(self):
        return hash((self.x, self.y, self.w, self.h))


# ==================== Touch ====================

class Touch:
    """Touch event. location, prev_location, touch_id."""
    __slots__ = ('_location', '_prev_location', 'touch_id')

    def __init__(self, x: float, y: float, prev_x: float, prev_y: float, touch_id: int):
        self._location = Point(x, y)
        self._prev_location = Point(prev_x, prev_y)
        self.touch_id = touch_id

    @property
    def location(self) -> Point:
        return self._location

    @property
    def prev_location(self) -> Point:
        return self._prev_location


# ==================== Contact（碰撞回调，Pythonista 兼容）====================

class Contact:
    """Collision contact passed to Scene.contact_began(). node_a/node_b 与 body_a/body_b 同指（兼容 physics_test）。"""
    __slots__ = ('node_a', 'node_b', 'contact_point', 'collision_impulse', 'body_a', 'body_b')

    def __init__(self, node_a: 'Node', node_b: 'Node', px: float, py: float, impulse: float):
        self.node_a = node_a
        self.node_b = node_b
        self.contact_point = Point(px, py)
        self.collision_impulse = float(impulse)
        self.body_a = node_a
        self.body_b = node_b


# ==================== Scene 回调分发 ====================

def _handle_callback(scene_id: str, event: str, *args: Any) -> None:
    """由 Swift UICallbackManager.triggerSceneCallback 调用的入口。"""
    import sys
    scene = _scene_registry.get(scene_id)
    if scene is None and _current_run_scene_id == scene_id and _current_run_scene is not None:
        scene = _current_run_scene
    if scene is None:
        if event == 'setup':
            print(f"[scene] setup: scene_id not in registry sid={scene_id!r}", file=sys.stderr, flush=True)
        return
    if event == 'setup':
        if len(args) >= 2:
            scene.size = Size(args[0], args[1])
            scene.bounds = Rect(0, 0, args[0], args[1])
        import time
        scene._scene_start_time = time.time()
        scene._t = 0.0
        scene._last_t = 0.0
        scene._dt = 0.0
        if getattr(scene, '_run_anti_alias', False) or getattr(scene, '_run_show_fps', False):
            try:
                _init_lib().scene_run_configure_view(
                    scene._scene_callback_id.encode('utf-8'),
                    1 if getattr(scene, '_run_anti_alias', False) else 0,
                    1 if getattr(scene, '_run_show_fps', False) else 0,
                )
            except Exception:
                pass
        if hasattr(scene, 'setup') and callable(getattr(scene, 'setup')):
            scene.setup()
    elif event == 'update' or event == 'update_and_draw':
        import time
        if getattr(scene, '_scene_start_time', None) is not None:
            scene._t = time.time() - scene._scene_start_time
        else:
            scene._t = 0.0
        scene._dt = scene._t - scene._last_t
        scene._last_t = scene._t
        # Pythonista 兼容：示例/教程常用 frame_count；在调用用户 update 前递增。
        scene._frame_count = getattr(scene, "_frame_count", 0) + 1
        if hasattr(scene, 'update') and callable(getattr(scene, 'update')):
            try:
                _needs_dt = getattr(scene, '_update_needs_dt', None)
                if _needs_dt is None:
                    import inspect
                    try:
                        sig = inspect.signature(scene.update)
                        # 不能把 self 算进去，否则 def update(self): 会被误判为「需要 dt」，
                        # 每帧先 update(dt) 再 TypeError 回退，既浪费又易混淆诊断。
                        _kinds = (
                            inspect.Parameter.POSITIONAL_ONLY,
                            inspect.Parameter.POSITIONAL_OR_KEYWORD,
                            inspect.Parameter.KEYWORD_ONLY,
                        )
                        _needs_dt = any(
                            p.kind in _kinds
                            and p.name != "self"
                            and p.default is inspect.Parameter.empty
                            for p in sig.parameters.values()
                        )
                    except (ValueError, TypeError):
                        _needs_dt = False
                    scene._update_needs_dt = _needs_dt
                if _needs_dt:
                    scene.update(scene._dt)
                else:
                    scene.update()
            except TypeError:
                try:
                    scene.update(scene._dt)
                except TypeError:
                    scene.update()
            except Exception as e:
                import sys
                print(f'[scene] update() error: {e}', file=sys.stderr)
        if event == 'update_and_draw':
            if hasattr(scene, 'draw') and callable(getattr(scene, 'draw')):
                import scene_drawing as _sd
                _sd._begin_frame()
                try:
                    scene.draw()
                except Exception as e:
                    import sys
                    print(f'[scene] draw() error: {e}', file=sys.stderr)
                finally:
                    _sd._end_frame()
            _init_lib().scene_notify_draw_finished()
    elif event == 'draw':
        if hasattr(scene, 'draw') and callable(getattr(scene, 'draw')):
            import scene_drawing as _sd
            _sd._begin_frame()
            try:
                scene.draw()
            except Exception as e:
                import sys
                print(f'[scene] draw() error: {e}', file=sys.stderr)
            finally:
                _sd._end_frame()
        _init_lib().scene_notify_draw_finished()
    elif event == 'contact_began':
        # args: [px, py, impulse], strings: [idA, idB]
        if hasattr(scene, 'contact_began') and callable(getattr(scene, 'contact_began')):
            # 在 triggerSceneCallback 中，stringArgs 是 [idA, idB]
            if len(args) >= 5:
                # 注意：triggerSceneCallback 将 stringArgs 拼接在 args (double) 之后
                id_a = args[3]
                id_b = args[4]
                node_a = _node_registry.get(id_a)
                node_b = _node_registry.get(id_b)
                if node_a and node_b:
                    contact = Contact(node_a, node_b, args[0], args[1], args[2])
                    scene.contact_began(contact)
        _init_lib().scene_notify_draw_finished()
    elif event == 'touch_began':
        if len(args) >= 5:
            t = Touch(args[1], args[2], args[3], args[4], int(args[0]))
            scene._touches[t.touch_id] = t
            if hasattr(scene, 'touch_began') and callable(getattr(scene, 'touch_began')):
                scene.touch_began(t)
    elif event == 'touch_moved':
        if len(args) >= 5:
            t = Touch(args[1], args[2], args[3], args[4], int(args[0]))
            scene._touches[t.touch_id] = t
            if hasattr(scene, 'touch_moved') and callable(getattr(scene, 'touch_moved')):
                scene.touch_moved(t)
    elif event == 'touch_ended':
        if len(args) >= 5:
            t = Touch(args[1], args[2], args[3], args[4], int(args[0]))
            scene._touches.pop(t.touch_id, None)
            if hasattr(scene, 'touch_ended') and callable(getattr(scene, 'touch_ended')):
                scene.touch_ended(t)
    elif event == 'did_evaluate_actions':
        if hasattr(scene, 'did_evaluate_actions') and callable(getattr(scene, 'did_evaluate_actions')):
            try:
                scene.did_evaluate_actions()
            except Exception as e:
                import sys
                print(f'[scene] did_evaluate_actions() error: {e}', file=sys.stderr)
    elif event == 'action_call':
        if len(args) >= 1 and hasattr(scene, '_action_callbacks'):
            cb_id = str(args[0])
            fn = getattr(scene, '_action_callbacks', {}).get(cb_id)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    import traceback
                    traceback.print_exc()
    elif event == 'action_call_progress':
        if len(args) >= 3 and hasattr(scene, '_action_callbacks'):
            progress = float(args[0])
            cb_id = str(args[1])
            node_id = str(args[2])
            fn = getattr(scene, '_action_callbacks', {}).get(cb_id)
            node_obj = _node_registry.get(node_id)
            if callable(fn) and node_obj is not None:
                try:
                    fn(node_obj, progress)
                except Exception:
                    import traceback
                    traceback.print_exc()
    elif event == 'pause':
        if hasattr(scene, 'pause') and callable(getattr(scene, 'pause')):
            scene.pause()
    elif event == 'resume':
        if hasattr(scene, 'resume') and callable(getattr(scene, 'resume')):
            scene.resume()
    elif event == 'stop':
        if hasattr(scene, 'stop') and callable(getattr(scene, 'stop')):
            scene.stop()
    elif event == 'did_change_size':
        if len(args) >= 2:
            scene.size = Size(args[0], args[1])
            scene.bounds = Rect(0, 0, args[0], args[1])
        if hasattr(scene, 'did_change_size') and callable(getattr(scene, 'did_change_size')):
            scene.did_change_size()


# ==================== SceneView（嵌入 ui）====================

class SceneView:
    """可嵌入 ui 的 Scene 容器。.view 为 ui.View，可 add_subview；.scene 设置后在该 view 内运行。"""
    def __init__(self) -> None:
        lib = _init_lib()
        ptr = lib.scene_create_scene_view()
        self._view_id = _decode_and_free_id(ptr) or ''
        if not self._view_id:
            raise RuntimeError("scene: 无法创建 SceneView")
        self._scene: Optional['Scene'] = None

    @property
    def view(self) -> 'Any':
        """返回可加入 ui 层级的 View（需 import ui）。"""
        try:
            import ui
            return ui.View(view_id=self._view_id)
        except Exception:
            return None

    @property
    def scene(self) -> Optional['Scene']:
        return self._scene

    @scene.setter
    def scene(self, value: Optional['Scene']) -> None:
        self._scene = value
        if value is None:
            return
        sid = getattr(value, '_scene_callback_id', None)
        if sid is None:
            sid = str(uuid.uuid4())
            _scene_registry[sid] = value
            value._scene_callback_id = sid
        _init_lib().scene_scene_view_set_scene(self._view_id.encode('utf-8'), sid.encode('utf-8'))

    @property
    def paused(self) -> bool:
        return getattr(self, '_paused', False)

    @paused.setter
    def paused(self, value: bool) -> None:
        self._paused = bool(value)
        _init_lib().scene_scene_view_set_paused(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def frame_interval(self) -> int:
        return getattr(self, '_frame_interval', 1)

    @frame_interval.setter
    def frame_interval(self, value: int) -> None:
        self._frame_interval = max(1, int(value))
        _init_lib().scene_scene_view_set_frame_interval(self._view_id.encode('utf-8'), self._frame_interval)

    @property
    def anti_alias(self) -> bool:
        return getattr(self, '_anti_alias', False)

    @anti_alias.setter
    def anti_alias(self, value: bool) -> None:
        self._anti_alias = bool(value)
        _init_lib().scene_scene_view_set_anti_alias(self._view_id.encode('utf-8'), 1 if value else 0)

    @property
    def shows_fps(self) -> bool:
        return getattr(self, '_shows_fps', False)

    @shows_fps.setter
    def shows_fps(self, value: bool) -> None:
        self._shows_fps = bool(value)
        _init_lib().scene_scene_view_set_shows_fps(self._view_id.encode('utf-8'), 1 if value else 0)


# ==================== Scene 基类与 run() ====================

class Scene:
    """Pythonista Scene. 子类重写 setup(), update(), draw(), touch_began 等。"""
    def __init__(self):
        self.size = Size(0, 0)
        self.bounds = Rect(0, 0, 0, 0)
        self._background_color = (0.2, 0.2, 0.2, 1.0)
        self._action_callbacks = {}
        self._scene_callback_id: Optional[str] = None
        self._physics_world = PhysicsWorld(self)
        self._t: float = 0.0
        self._dt: float = 0.0
        self._scene_start_time: Optional[float] = None
        self._last_t: float = 0.0
        self._touches: dict = {}
        self._children: List['Node'] = []
        self._presented_scene: Optional['Scene'] = None
        self._presenting_scene: Optional['Scene'] = None
        self._view = None
        self._effects_enabled = False
        self._crop_rect = None
        self._frame_count = 0

    @property
    def frame_count(self) -> int:
        """已从场景开始经过的帧数（与 Pythonista 常见用法兼容，在每次 update 回调开始时递增）。"""
        return getattr(self, "_frame_count", 0)

    @property
    def touches(self) -> dict:
        """Dictionary of all currently active touches, keyed by touch_id (Pythonista compatible)."""
        return getattr(self, '_touches', {})

    @property
    def t(self) -> float:
        """Time in seconds since the scene was started (Pythonista compatible)."""
        return getattr(self, '_t', 0.0)

    @property
    def dt(self) -> float:
        """Time in seconds since the last update() (Pythonista compatible)."""
        return getattr(self, '_dt', 0.0)

    @property
    def background_color(self):
        """Reading back always returns a 4-tuple (r, g, b, a) per Pythonista convention."""
        bc = self._background_color
        if isinstance(bc, (tuple, list)) and len(bc) >= 4:
            return tuple(bc[:4])
        return _parse_color_universal(bc)

    @background_color.setter
    def background_color(self, value) -> None:
        r, g, b, a = _parse_color_universal(value)
        self._background_color = (r, g, b, a)
        if self._scene_callback_id:
            _init_lib().scene_set_background_color(self._scene_callback_id.encode('utf-8'), r, g, b, a)

    @property
    def children(self) -> List['Node']:
        return list(self._children)

    @property
    def physics_world(self) -> "PhysicsWorld":
        return self._physics_world

    @property
    def safe_area_insets(self) -> "EdgeInsets":
        """Safe area insets (top, bottom, left, right) in scene points.
        Use to offset HUD elements away from notch/nav bar on all iOS versions."""
        return get_safe_area_insets()

    @property
    def effects_enabled(self) -> bool:
        """When False, the scene renders like a regular Node (per Pythonista, defaults to False for Scene)."""
        return self._effects_enabled

    @effects_enabled.setter
    def effects_enabled(self, value: bool) -> None:
        self._effects_enabled = bool(value)

    @property
    def crop_rect(self):
        return self._crop_rect

    @crop_rect.setter
    def crop_rect(self, value) -> None:
        self._crop_rect = value

    @property
    def view(self):
        """The View currently presenting the scene. May be None."""
        return self._view

    @property
    def presented_scene(self) -> Optional['Scene']:
        """The scene presented modally on top of this one, if any."""
        return self._presented_scene

    @property
    def presenting_scene(self) -> Optional['Scene']:
        """The scene that presented this one modally, if any."""
        return self._presenting_scene

    def setup(self) -> None:
        """Called once before the scene is shown. Override in subclass."""
        pass

    def update(self) -> None:
        """Called every frame. Override in subclass."""
        pass

    def draw(self) -> None:
        """Classic mode: called every frame. Prefer scene.background()/rect() or from scene import *; scene_drawing remains a compatibility shim."""
        pass

    def did_evaluate_actions(self) -> None:
        """Called after actions are evaluated each frame. Override in subclass."""
        pass

    def touch_began(self, touch: Touch) -> None:
        """Override in subclass."""
        pass

    def touch_moved(self, touch: Touch) -> None:
        """Override in subclass."""
        pass

    def touch_ended(self, touch: Touch) -> None:
        """Override in subclass."""
        pass

    def did_change_size(self) -> None:
        """Override when size/orientation changes."""
        pass

    def controller_changed(self, key: str, value) -> None:
        """Called when a game controller state changes. Override in subclass."""
        pass

    def present_modal_scene(self, other: 'Scene') -> None:
        """Present another scene as modal (on top of current). Registers other if needed."""
        other_id = getattr(other, '_scene_callback_id', None)
        if other_id is None:
            other_id = str(uuid.uuid4())
            _scene_registry[other_id] = other
            other._scene_callback_id = other_id
        self._presented_scene = other
        other._presenting_scene = self
        _init_lib().scene_present_modal_scene(self._scene_callback_id.encode('utf-8'), other_id.encode('utf-8'))

    def dismiss_modal_scene(self) -> None:
        """Dismiss the scene being presented modally."""
        if self._presented_scene:
            self._presented_scene._presenting_scene = None
            self._presented_scene = None
        if self._scene_callback_id:
            _init_lib().scene_dismiss_modal_scene(self._scene_callback_id.encode('utf-8'))

    def pause(self) -> None:
        """Override when app goes to background."""
        pass

    def resume(self) -> None:
        """Override when app returns to foreground."""
        pass

    def stop(self) -> None:
        """Override when scene is closed."""
        pass

    def add_child(self, node: 'Node') -> None:
        """Add a node to the scene (root)."""
        if self._scene_callback_id and hasattr(node, '_node_id'):
            pid = ctypes.create_string_buffer(self._scene_callback_id.encode('utf-8'))
            cid = ctypes.create_string_buffer(node._node_id.encode('utf-8'))
            _init_lib().scene_node_add_child(pid, cid)
        if hasattr(node, '_parent') and node._parent is not None and hasattr(node._parent, '_children'):
            try: node._parent._children.remove(node)
            except ValueError: pass
        if hasattr(node, '_parent'):
            node._parent = self
        if node not in self._children:
            self._children.append(node)

    def remove_all_children(self) -> None:
        """Remove all child nodes."""
        if self._scene_callback_id:
            _init_lib().scene_scene_remove_all_children(self._scene_callback_id.encode('utf-8'))
        for child in self._children:
            if hasattr(child, '_parent'):
                child._parent = None
        self._children.clear()


def run(
    scene: Scene, *,
    orientation: int = 0,
    frame_interval: int = 1,
    anti_alias: bool = False,
    show_fps: bool = False,
    multi_touch: bool = True,
    _mode: str = "auto",
) -> None:
    """Run the given Scene fullscreen. Pythonista-compatible.
    
    _mode: 'auto' (兼容旧行为，pyThread 执行) 或 'main' (主线程模式，所有回调在主线程执行)。
    IDE 的 'Scene 模式运行' 入口会自动设置 _mode='main'。
    """
    global _current_run_scene_id, _current_run_scene
    lib = _init_lib()
    scene_id = str(uuid.uuid4())
    _scene_registry[scene_id] = scene
    scene._scene_callback_id = scene_id
    _current_run_scene_id = scene_id
    _current_run_scene = scene
    close_id = str(uuid.uuid4())

    def on_close():
        global _current_run_scene_id, _current_run_scene
        _scene_registry.pop(scene_id, None)
        if _current_run_scene_id == scene_id:
            _current_run_scene_id = None
            _current_run_scene = None
        if hasattr(scene, 'stop') and callable(getattr(scene, 'stop')):
            scene.stop()

    _callbacks[close_id] = on_close
    scene._run_anti_alias = anti_alias
    scene._run_show_fps = show_fps

    sid_b = ctypes.create_string_buffer(scene_id.encode('utf-8'))
    cid_b = ctypes.create_string_buffer(close_id.encode('utf-8'))
    if _mode == "main":
        lib.scene_run_main(sid_b, orientation, frame_interval, cid_b)
    else:
        lib.scene_run(sid_b, orientation, frame_interval, cid_b)


# ==================== 常量（与 Pythonista 一致）====================

DEFAULT_ORIENTATION = 0
PORTRAIT = 1
LANDSCAPE = 2

BLEND_NORMAL = 0
BLEND_ADD = 1
BLEND_MULTIPLY = 2

TIMING_LINEAR = 0
TIMING_EASE_IN = 1
TIMING_EASE_IN_2 = 2
TIMING_EASE_OUT = 3
TIMING_EASE_OUT_2 = 4
TIMING_EASE_IN_OUT = 5
TIMING_SINODIAL = 6
TIMING_ELASTIC_IN = 7
TIMING_ELASTIC_OUT = 8
TIMING_ELASTIC_IN_OUT = 9
TIMING_BOUNCE_IN = 10
TIMING_BOUNCE_OUT = 11
TIMING_BOUNCE_IN_OUT = 12
TIMING_EASE_BACK_IN = 13
TIMING_EASE_BACK_OUT = 14
TIMING_EASE_BACK_IN_OUT = 15

FILTERING_LINEAR = 0
FILTERING_NEAREST = 1


# ==================== 全局函数 ====================

def get_screen_size() -> Size:
    """Screen size in points."""
    lib = _init_lib()
    w, h = ctypes.c_double(), ctypes.c_double()
    lib.scene_get_screen_size(ctypes.byref(w), ctypes.byref(h))
    return Size(w.value, h.value)


def get_screen_scale() -> float:
    """Screen scale factor (e.g. 2.0 for Retina)."""
    return _init_lib().scene_get_screen_scale()


def gravity() -> Vector3:
    """Device gravity vector (x, y, z). 0.0–1.0."""
    lib = _init_lib()
    x, y, z = ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    lib.scene_gravity(ctypes.byref(x), ctypes.byref(y), ctypes.byref(z))
    return Vector3(x.value, y.value, z.value)


def get_safe_area_insets() -> EdgeInsets:
    """Returns the current safe area insets (top, bottom, left, right) in scene points."""
    try:
        lib = _init_lib()
        t, b, l, r = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
        lib.scene_get_safe_area_insets(ctypes.byref(t), ctypes.byref(b), ctypes.byref(l), ctypes.byref(r))
        return EdgeInsets(t.value, b.value, l.value, r.value)
    except (AttributeError, OSError, Exception):
        return EdgeInsets(0, 0, 0, 0)


def play_effect(name: str, volume: float = 1.0, pitch: float = 1.0):
    """Play a project-local sound effect through the shared sound module."""
    import sound

    sound.play_effect(name, volume=volume, pitch=pitch)


def get_image_path(name: str) -> Optional[str]:
    """Path for built-in image in app bundle (e.g. 'icon' -> '.../icon.png'). Returns None if not found."""
    ptr = _init_lib().scene_get_image_path(name.encode('utf-8'))
    return _decode_and_free_id(ptr) if ptr else None


def get_controllers() -> list:
    """Return the current state of all connected MFi game controllers as a list of dicts."""
    return []


# ==================== Texture（与 Pythonista 一致）====================

class Texture:
    """纹理：Texture(name) 或 Texture(ui.Image)。用于 SpriteNode(texture=...)。"""
    def __init__(self, name_or_image: Any) -> None:
        lib = _init_lib()
        if name_or_image is None:
            self._texture_id = ''
            return
        if isinstance(name_or_image, str):
            # 优先尝试从文件加载
            import os
            if os.path.exists(name_or_image):
                ptr = lib.scene_texture_create_from_file(name_or_image.encode('utf-8'))
                self._texture_id = _decode_and_free_id(ptr) or ''
            else:
                self._texture_id = name_or_image
            return
        # ui.Image 或带 to_png/to_base64 的对象
        b64: Optional[str] = None
        if hasattr(name_or_image, 'to_base64') and callable(name_or_image.to_base64):
            b64 = name_or_image.to_base64()
        elif hasattr(name_or_image, 'to_png') and callable(name_or_image.to_png):
            import base64
            b64 = base64.b64encode(name_or_image.to_png()).decode('ascii')
        if b64:
            ptr = lib.scene_texture_create_from_image_base64(b64.encode('utf-8'))
            self._texture_id = _decode_and_free_id(ptr) or ''
        else:
            self._texture_id = ''

    @property
    def size(self) -> 'Size':
        lib = _init_lib()
        if not self._texture_id: return Size(0, 0)
        w, h = ctypes.c_double(), ctypes.c_double()
        lib.scene_texture_get_size(self._texture_id.encode('utf-8'), ctypes.byref(w), ctypes.byref(h))
        return Size(w.value, h.value)

    @property
    def filtering_mode(self) -> int:
        return getattr(self, '_filtering_mode', FILTERING_LINEAR)

    @filtering_mode.setter
    def filtering_mode(self, value: int) -> None:
        self._filtering_mode = int(value)
        if self._texture_id:
            _init_lib().scene_texture_set_filtering_mode(self._texture_id.encode('utf-8'), int(value))

    def subtexture(self, rect) -> 'Texture':
        """Return a sub-region of this texture. rect is (x, y, w, h) in 0-1 normalized coords."""
        lib = _init_lib()
        if not self._texture_id:
            return Texture(None)
        if isinstance(rect, Rect):
            x, y, w, h = rect.x, rect.y, rect.w, rect.h
        elif isinstance(rect, (tuple, list)) and len(rect) >= 4:
            x, y, w, h = float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])
        else:
            return Texture(None)
        ptr = lib.scene_texture_subtexture(self._texture_id.encode('utf-8'), x, y, w, h)
        tex = Texture(None)
        tex._texture_id = _decode_and_free_id(ptr) or ''
        return tex


# ==================== Node / SpriteNode / Action（与 Pythonista 一致）====================

def _decode_and_free_id(ptr) -> Optional[str]:
    if ptr is None:
        return None
    addr = int(ptr) if isinstance(ptr, (int, type(ctypes.c_void_p().value))) else ptr
    s = ctypes.string_at(addr).decode('utf-8')
    _init_lib().scene_free_string(ctypes.cast(ctypes.c_void_p(addr), ctypes.c_char_p))
    return s


class PhysicsWorld:
    """SKPhysicsWorld wrapper."""
    def __init__(self, scene: 'Scene'):
        self._scene = scene

    @property
    def gravity(self) -> Vector2:
        return Vector2(0, -9.8) # Default, could be fetched via bridge

    @gravity.setter
    def gravity(self, v: Sequence[float]):
        sid = getattr(self._scene, '_scene_callback_id', None)
        if sid:
            _init_lib().scene_set_gravity(sid.encode('utf-8'), float(v[0]), float(v[1]))


class PhysicsBody:
    """SKPhysicsBody wrapper."""
    def __init__(self, type: str = 'rect', size: Optional[Tuple[float, float]] = None):
        self.type = type
        self.size = size or (100.0, 100.0)
        self._node = None
        self._node_id = None
        # Deferred property values
        self._props = {
            0: True,  # gravity
            1: True,  # rotation
            2: True,  # dynamic
            3: 0.2,   # restitution
            4: 0.2,   # friction
            5: 0.1,   # linear damping
            6: 0.1,   # angular damping
        }
        # 碰撞分类掩码（SpriteKit 32 位），默认全开
        self._category_bitmask: int = 0xFFFFFFFF
        self._collision_bitmask: int = 0xFFFFFFFF
        self._contact_test_bitmask: int = 0xFFFFFFFF

    @classmethod
    def rectangle(cls, width: float = 0, height: float = 0, w: float = 0, h: float = 0) -> 'PhysicsBody':
        rw = float(width or w)
        rh = float(height or h)
        return cls('rect', (rw, rh))

    @classmethod
    def circle(cls, radius: float = 0, r: float = 0) -> 'PhysicsBody':
        rv = float(radius or r)
        return cls('circle', (rv*2, rv*2))

    def _bind_to_node(self, node: 'Node'):
        self._node = node
        self._node_id = node._node_id
        lib = _init_lib()
        btype = 1 if self.type == 'circle' else 0
        lib.scene_node_set_physics_body(self._node_id.encode('utf-8'), btype, float(self.size[0]), float(self.size[1]))
        lib.scene_node_set_physics_bitmask(
            self._node_id.encode('utf-8'),
            self._category_bitmask & 0xFFFFFFFF,
            self._collision_bitmask & 0xFFFFFFFF,
            self._contact_test_bitmask & 0xFFFFFFFF,
        )
        # Apply all deferred properties
        for idx, val in self._props.items():
            self._set_prop(idx, val)

    def _set_prop(self, prop_idx: int, val: float):
        self._props[prop_idx] = val
        if self._node_id:
            _init_lib().scene_node_set_physics_property(self._node_id.encode('utf-8'), prop_idx, float(val))

    @property
    def affected_by_gravity(self) -> bool: return self._props[0]
    @affected_by_gravity.setter
    def affected_by_gravity(self, v: bool): self._set_prop(0, 1.0 if v else 0.0)

    @property
    def allows_rotation(self) -> bool: return self._props[1]
    @allows_rotation.setter
    def allows_rotation(self, v: bool): self._set_prop(1, 1.0 if v else 0.0)

    @property
    def dynamic(self) -> bool: return self._props[2]
    @dynamic.setter
    def dynamic(self, v: bool): self._set_prop(2, 1.0 if v else 0.0)

    @property
    def restitution(self) -> float: return self._props[3]
    @restitution.setter
    def restitution(self, v: float): self._set_prop(3, v)

    @property
    def friction(self) -> float: return self._props[4]
    @friction.setter
    def friction(self, v: float): self._set_prop(4, v)

    @property
    def linear_damping(self) -> float: return self._props[5]
    @linear_damping.setter
    def linear_damping(self, v: float): self._set_prop(5, float(v))

    @property
    def angular_damping(self) -> float: return self._props[6]
    @angular_damping.setter
    def angular_damping(self, v: float): self._set_prop(6, float(v))

    @property
    def mass(self) -> float: return self._props.get(7, 1.0)
    @mass.setter
    def mass(self, v: float): self._set_prop(7, float(v))

    @property
    def density(self) -> float: return self._props.get(8, 1.0)
    @density.setter
    def density(self, v: float): self._set_prop(8, float(v))

    @property
    def angular_velocity(self) -> float:
        if not self._node_id: return 0.0
        av = ctypes.c_double()
        _init_lib().scene_node_get_angular_velocity(self._node_id.encode('utf-8'), ctypes.byref(av))
        return av.value

    @angular_velocity.setter
    def angular_velocity(self, v: float):
        if self._node_id:
            _init_lib().scene_node_set_angular_velocity(self._node_id.encode('utf-8'), float(v))

    @property
    def velocity(self) -> Vector2:
        if not self._node_id: return Vector2(0, 0)
        vx, vy = ctypes.c_double(), ctypes.c_double()
        _init_lib().scene_node_get_velocity(self._node_id.encode('utf-8'), ctypes.byref(vx), ctypes.byref(vy))
        return Vector2(vx.value, vy.value)

    @velocity.setter
    def velocity(self, v: Sequence[float]):
        if self._node_id:
            _init_lib().scene_node_set_velocity(self._node_id.encode('utf-8'), float(v[0]), float(v[1]))

    def apply_impulse(self, *args):
        """Apply impulse: apply_impulse((dx, dy)) or apply_impulse(dx, dy)."""
        if len(args) == 1 and isinstance(args[0], (tuple, list, Vector2)):
            x, y = float(args[0][0]), float(args[0][1])
        elif len(args) >= 2:
            x, y = float(args[0]), float(args[1])
        else:
            return
        if self._node_id:
            _init_lib().scene_node_apply_impulse(self._node_id.encode('utf-8'), x, y)

    def apply_force(self, *args):
        """Apply force: apply_force((fx, fy)) or apply_force(fx, fy)."""
        if len(args) == 1 and isinstance(args[0], (tuple, list, Vector2)):
            x, y = float(args[0][0]), float(args[0][1])
        elif len(args) >= 2:
            x, y = float(args[0]), float(args[1])
        else:
            return
        if self._node_id:
            _init_lib().scene_node_apply_force(self._node_id.encode('utf-8'), x, y)

    def _apply_bitmask(self) -> None:
        if self._node_id:
            _init_lib().scene_node_set_physics_bitmask(
                self._node_id.encode('utf-8'),
                self._category_bitmask & 0xFFFFFFFF,
                self._collision_bitmask & 0xFFFFFFFF,
                self._contact_test_bitmask & 0xFFFFFFFF,
            )

    @property
    def category_bitmask(self) -> int:
        """SpriteKit 分类掩码，用于 contact_began 过滤（Pythonista 兼容）。"""
        return self._category_bitmask

    @category_bitmask.setter
    def category_bitmask(self, v: int) -> None:
        self._category_bitmask = int(v) & 0xFFFFFFFF
        self._apply_bitmask()

    @property
    def collision_bitmask(self) -> int:
        """与哪些 category 发生物理碰撞。"""
        return self._collision_bitmask

    @collision_bitmask.setter
    def collision_bitmask(self, v: int) -> None:
        self._collision_bitmask = int(v) & 0xFFFFFFFF
        self._apply_bitmask()

    @property
    def contact_test_bitmask(self) -> int:
        """与哪些 category 触发 contact_began 回调。"""
        return self._contact_test_bitmask

    @contact_test_bitmask.setter
    def contact_test_bitmask(self, v: int) -> None:
        self._contact_test_bitmask = int(v) & 0xFFFFFFFF
        self._apply_bitmask()


class Joint:
    """Base class for physics joints."""
    def __init__(self, node_a: 'Node', node_b: 'Node'):
        self.node_a = node_a
        self.node_b = node_b


class PinJoint(Joint):
    """Allows two nodes to rotate around a single pin point."""
    def __init__(self, node_a: 'Node', node_b: 'Node', anchor: Tuple[float, float]):
        super().__init__(node_a, node_b)
        _init_lib().scene_joint_create_pin(
            node_a._node_id.encode('utf-8'),
            node_b._node_id.encode('utf-8'),
            float(anchor[0]), float(anchor[1])
        )


class SpringJoint(Joint):
    """Connects two nodes with a spring."""
    def __init__(self, node_a: 'Node', node_b: 'Node', anchor_a: Tuple[float, float], anchor_b: Tuple[float, float], *, damping: float = 0.5, frequency: float = 1.0):
        super().__init__(node_a, node_b)
        _init_lib().scene_joint_create_spring(
            node_a._node_id.encode('utf-8'),
            node_b._node_id.encode('utf-8'),
            float(anchor_a[0]), float(anchor_a[1]),
            float(anchor_b[0]), float(anchor_b[1]),
            float(damping), float(frequency)
        )


class RopeJoint(Joint):
    """Connects two nodes with a rope that limits their distance."""
    def __init__(self, node_a: 'Node', node_b: 'Node', anchor_a: Tuple[float, float], anchor_b: Tuple[float, float]):
        super().__init__(node_a, node_b)
        _init_lib().scene_joint_create_rope(
            node_a._node_id.encode('utf-8'),
            node_b._node_id.encode('utf-8'),
            float(anchor_a[0]), float(anchor_a[1]),
            float(anchor_b[0]), float(anchor_b[1])
        )


class Shader:
    """Custom fragment shader for nodes."""
    def __init__(self, source: str):
        self.source = source
        self._node = None

    def set_uniform(self, name: str, value):
        """Set a shader uniform value. Supports float, (x,y), (x,y,z), (x,y,z,w), or Texture."""
        if not self._node:
            return
        lib = _init_lib()
        nid = self._node._node_id.encode('utf-8')
        name_b = name.encode('utf-8')
        if isinstance(value, (int, float)):
            lib.scene_node_set_shader_uniform(nid, name_b, float(value))
        elif isinstance(value, (tuple, list)):
            vals = [float(v) for v in value]
            if len(vals) == 2:
                lib.scene_node_set_shader_uniform_vec(nid, name_b, len(vals), vals[0], vals[1], 0.0, 0.0)
            elif len(vals) == 3:
                lib.scene_node_set_shader_uniform_vec(nid, name_b, len(vals), vals[0], vals[1], vals[2], 0.0)
            elif len(vals) >= 4:
                lib.scene_node_set_shader_uniform_vec(nid, name_b, len(vals), vals[0], vals[1], vals[2], vals[3])
        elif hasattr(value, '_texture_id'):
            lib.scene_node_set_shader_uniform_texture(nid, name_b, value._texture_id.encode('utf-8'))

    def get_uniform(self, name: str):
        """Return the current value of a float uniform, or None if not found."""
        if not self._node:
            return None
        lib = _init_lib()
        out = ctypes.c_double()
        ok = lib.scene_node_get_shader_uniform(
            self._node._node_id.encode('utf-8'),
            name.encode('utf-8'),
            ctypes.byref(out)
        )
        if ok:
            return out.value
        return None

    def get_uniform_vec(self, name: str):
        """Return a vec uniform as a tuple, or None if not found.

        The returned tuple length matches the original set_uniform call (2-4 floats).
        """
        if not self._node:
            return None
        lib = _init_lib()
        out = (ctypes.c_double * 4)()
        count = lib.scene_node_get_shader_uniform_vec(
            self._node._node_id.encode('utf-8'),
            name.encode('utf-8'),
            out
        )
        if count <= 0:
            return None
        return tuple(out[i] for i in range(count))


class Node:
    """Base node. position, rotation, alpha, z_position, add_child, run_action."""
    def __init__(self, position: Tuple[float, float] = (0, 0), *, z_position: float = 0, scale: float = 1,
                 x_scale: float = 1, y_scale: float = 1, alpha: float = 1, parent: Optional['Node'] = None, **kwargs):
        lib = _init_lib()
        ptr = lib.scene_create_node()
        self._node_id = _decode_and_free_id(ptr)
        if not self._node_id:
            raise RuntimeError("scene: unable to create Node")
        _node_registry[self._node_id] = self
        self._children: List['Node'] = []
        self._parent: Optional[Any] = None
        self.position = position
        self.z_position = z_position
        if scale != 1:
            self.x_scale = scale
            self.y_scale = scale
        else:
            self.x_scale = x_scale
            self.y_scale = y_scale
        self.alpha = alpha
        if parent is not None:
            parent.add_child(self)

    @property
    def position(self) -> Point:
        lib = _init_lib()
        x, y = ctypes.c_double(), ctypes.c_double()
        lib.scene_node_get_position(self._node_id.encode('utf-8'), ctypes.byref(x), ctypes.byref(y))
        return Point(x.value, y.value)

    @position.setter
    def position(self, value) -> None:
        lib = _init_lib()
        if hasattr(value, 'x') and hasattr(value, 'y'):
            x, y = float(value.x), float(value.y)
        else:
            x = float(value[0])
            y = float(value[1]) if len(value) > 1 else x
        lib.scene_node_set_position(self._node_id.encode('utf-8'), x, y)

    @property
    def rotation(self) -> float:
        """Rotation in radians (Pythonista compatible, read-only from bridge)."""
        lib = _init_lib()
        r = ctypes.c_double()
        lib.scene_node_get_rotation(self._node_id.encode('utf-8'), ctypes.byref(r))
        return r.value

    @rotation.setter
    def rotation(self, value: float) -> None:
        _init_lib().scene_node_set_rotation(self._node_id.encode('utf-8'), float(value))

    @property
    def x_scale(self) -> float:
        lib = _init_lib()
        s = ctypes.c_double()
        lib.scene_node_get_x_scale(self._node_id.encode('utf-8'), ctypes.byref(s))
        return s.value

    @x_scale.setter
    def x_scale(self, value: float) -> None:
        _init_lib().scene_node_set_x_scale(self._node_id.encode('utf-8'), float(value))

    @property
    def y_scale(self) -> float:
        lib = _init_lib()
        s = ctypes.c_double()
        lib.scene_node_get_y_scale(self._node_id.encode('utf-8'), ctypes.byref(s))
        return s.value

    @y_scale.setter
    def y_scale(self, value: float) -> None:
        _init_lib().scene_node_set_y_scale(self._node_id.encode('utf-8'), float(value))

    @property
    def children(self) -> List['Node']:
        return list(self._children)

    @property
    def parent(self) -> Optional[Any]:
        return self._parent

    @property
    def scale(self) -> float:
        return self.x_scale

    @scale.setter
    def scale(self, value: float) -> None:
        self.x_scale = float(value)
        self.y_scale = float(value)

    @property
    def alpha(self) -> float:
        lib = _init_lib()
        a = ctypes.c_double()
        lib.scene_node_get_alpha(self._node_id.encode('utf-8'), ctypes.byref(a))
        return a.value

    @alpha.setter
    def alpha(self, value: float) -> None:
        _init_lib().scene_node_set_alpha(self._node_id.encode('utf-8'), float(value))

    @property
    def shader(self) -> Optional[Shader]:
        return getattr(self, '_shader', None)

    @shader.setter
    def shader(self, value: Optional[Shader]) -> None:
        self._shader = value
        lib = _init_lib()
        if value:
            value._node = self
            lib.scene_node_set_shader(self._node_id.encode('utf-8'), value.source.encode('utf-8'))
        else:
            lib.scene_node_set_shader(self._node_id.encode('utf-8'), None)

    @property
    def z_position(self) -> float:
        return getattr(self, '_z_position', 0.0)
    @z_position.setter
    def z_position(self, value: float) -> None:
        self._z_position = float(value)
        _init_lib().scene_node_set_z_position(self._node_id.encode('utf-8'), self._z_position)

    @property
    def physics_body(self) -> Optional[PhysicsBody]:
        return getattr(self, '_physics_body', None)

    @physics_body.setter
    def physics_body(self, value: Optional[PhysicsBody]):
        if value:
            value._bind_to_node(self)
        self._physics_body = value

    def add_child(self, node: 'Node') -> None:
        pid = ctypes.create_string_buffer(self._node_id.encode('utf-8'))
        cid = ctypes.create_string_buffer(node._node_id.encode('utf-8'))
        _init_lib().scene_node_add_child(pid, cid)
        if hasattr(node, '_parent') and node._parent is not None and hasattr(node._parent, '_children'):
            try: node._parent._children.remove(node)
            except ValueError: pass
        node._parent = self
        if node not in self._children:
            self._children.append(node)

    def remove_from_parent(self) -> None:
        _init_lib().scene_node_remove_from_parent(self._node_id.encode('utf-8'))
        if self._parent is not None and hasattr(self._parent, '_children'):
            try: self._parent._children.remove(self)
            except ValueError: pass
        self._parent = None

    def remove_all_children(self) -> None:
        _init_lib().scene_node_remove_all_children(self._node_id.encode('utf-8'))
        for child in self._children:
            if hasattr(child, '_parent'):
                child._parent = None
        self._children.clear()

    def convert_point(self, point, to_node: 'Node') -> Point:
        """Convert point from this node's coordinate space to another node's."""
        lib = _init_lib()
        px, py = (float(point[0]), float(point[1])) if isinstance(point, (tuple, list)) else (float(point.x), float(point.y))
        ox, oy = ctypes.c_double(), ctypes.c_double()
        from_id = self._node_id
        to_id = to_node._node_id if hasattr(to_node, '_node_id') else getattr(to_node, '_scene_callback_id', '')
        lib.scene_node_convert_point(from_id.encode('utf-8'), to_id.encode('utf-8'), px, py, ctypes.byref(ox), ctypes.byref(oy))
        return Point(ox.value, oy.value)

    def run_action(self, action: 'Action', key: Optional[str] = None) -> None:
        if not hasattr(action, '_action_id') or not action._action_id:
            return
        lib = _init_lib()
        key_b = key.encode('utf-8') if key else None
        lib.scene_node_run_action(self._node_id.encode('utf-8'), action._action_id.encode('utf-8'), key_b)

    def remove_action(self, key: str) -> None:
        _init_lib().scene_node_remove_action(self._node_id.encode('utf-8'), key.encode('utf-8'))

    def remove_all_actions(self) -> None:
        _init_lib().scene_node_remove_all_actions(self._node_id.encode('utf-8'))

    @property
    def frame(self) -> 'Rect':
        lib = _init_lib()
        x, y, w, h = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
        lib.scene_node_get_frame(self._node_id.encode('utf-8'), ctypes.byref(x), ctypes.byref(y), ctypes.byref(w), ctypes.byref(h))
        return Rect(x.value, y.value, w.value, h.value)

    @property
    def bbox(self) -> 'Rect':
        lib = _init_lib()
        x, y, w, h = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
        lib.scene_node_get_bbox(self._node_id.encode('utf-8'), ctypes.byref(x), ctypes.byref(y), ctypes.byref(w), ctypes.byref(h))
        return Rect(x.value, y.value, w.value, h.value)

    @property
    def blend_mode(self) -> int:
        return getattr(self, '_blend_mode', 0)

    @blend_mode.setter
    def blend_mode(self, value: int) -> None:
        self._blend_mode = int(value)
        _init_lib().scene_node_set_blend_mode(self._node_id.encode('utf-8'), self._blend_mode)

    @property
    def speed(self) -> float:
        lib = _init_lib()
        s = ctypes.c_double()
        lib.scene_node_get_speed(self._node_id.encode('utf-8'), ctypes.byref(s))
        return s.value

    @speed.setter
    def speed(self, value: float) -> None:
        _init_lib().scene_node_set_speed(self._node_id.encode('utf-8'), float(value))

    @property
    def paused(self) -> bool:
        lib = _init_lib()
        v = ctypes.c_double()
        lib.scene_node_get_paused(self._node_id.encode('utf-8'), ctypes.byref(v))
        return v.value > 0.5

    @paused.setter
    def paused(self, value: bool) -> None:
        _init_lib().scene_node_set_paused(self._node_id.encode('utf-8'), 1 if value else 0)

    @property
    def scene(self) -> Optional['Scene']:
        """Return the Scene containing this node (walk parent chain)."""
        current = self._parent
        while current is not None:
            if isinstance(current, Scene):
                return current
            current = getattr(current, '_parent', None)
        return None

    def point_to_scene(self, point) -> 'Point':
        """Convert a point from this node's coordinate system to the scene's coordinate system."""
        scene_obj = self.scene
        if scene_obj is None:
            raise ValueError("Node is not part of a scene")
        return self.convert_point(point, scene_obj)

    def point_from_scene(self, point) -> 'Point':
        """Convert a point from the scene's coordinate system to this node's coordinate system."""
        scene_obj = self.scene
        if scene_obj is None:
            raise ValueError("Node is not part of a scene")
        lib = _init_lib()
        px, py = (float(point[0]), float(point[1])) if isinstance(point, (tuple, list)) else (float(point.x), float(point.y))
        ox, oy = ctypes.c_double(), ctypes.c_double()
        scene_id = getattr(scene_obj, '_scene_callback_id', '')
        lib.scene_node_convert_point(scene_id.encode('utf-8'), self._node_id.encode('utf-8'), px, py, ctypes.byref(ox), ctypes.byref(oy))
        return Point(ox.value, oy.value)

    def render_to_texture(self, crop_rect=None) -> 'Texture':
        """Create a Texture by rendering a snapshot of this node and children."""
        lib = _init_lib()
        if crop_rect is not None:
            if isinstance(crop_rect, Rect):
                x, y, w, h = crop_rect.x, crop_rect.y, crop_rect.w, crop_rect.h
            else:
                x, y, w, h = float(crop_rect[0]), float(crop_rect[1]), float(crop_rect[2]), float(crop_rect[3])
            ptr = lib.scene_node_render_to_texture(self._node_id.encode('utf-8'), x, y, w, h)
        else:
            ptr = lib.scene_node_render_to_texture(self._node_id.encode('utf-8'), 0, 0, 0, 0)
        tex = Texture(None)
        tex._texture_id = _decode_and_free_id(ptr) or ''
        return tex


class SpriteNode(Node):
    """Sprite node: texture or color rect. texture can be str, Texture, or None (solid color)."""
    def __init__(self, texture=None, position=(0, 0), *, z_position: float = 0.0,
                 scale: float = 1.0, x_scale: float = 1.0, y_scale: float = 1.0,
                 alpha: float = 1.0, speed: float = 1.0, parent=None,
                 size=None, color='white', blend_mode: int = 0, **kwargs):
        lib = _init_lib()
        name_b = None
        r, g, b, a = 1, 1, 1, 1
        w, h = 0, 0
        if isinstance(texture, str):
            name_b = texture.encode('utf-8')
        elif hasattr(texture, '_texture_id') and getattr(texture, '_texture_id'):
            name_b = getattr(texture, '_texture_id').encode('utf-8')
        elif texture is not None:
            name_b = b''
        if size:
            w, h = size[0], size[1]
        if color:
            r, g, b, a = _parse_color_universal(color)
        ptr = lib.scene_create_sprite_node(name_b, r, g, b, a, w, h)
        self._node_id = _decode_and_free_id(ptr)
        if not self._node_id:
            raise RuntimeError("scene: unable to create SpriteNode")
        _node_registry[self._node_id] = self
        self._children: List['Node'] = []
        self._parent: Optional[Any] = None
        self.position = position
        self.z_position = z_position
        if scale != 1.0:
            self.x_scale = float(scale)
            self.y_scale = float(scale)
        else:
            if x_scale != 1.0:
                self.x_scale = float(x_scale)
            if y_scale != 1.0:
                self.y_scale = float(y_scale)
        self.alpha = float(alpha)
        if speed != 1.0:
            self.speed = float(speed)
        if blend_mode != 0:
            self.blend_mode = blend_mode
        if parent is not None:
            parent.add_child(self)

    @property
    def size(self) -> Size:
        lib = _init_lib()
        w, h = ctypes.c_double(), ctypes.c_double()
        lib.scene_node_get_size(self._node_id.encode('utf-8'), ctypes.byref(w), ctypes.byref(h))
        return Size(w.value, h.value)

    @size.setter
    def size(self, value) -> None:
        if hasattr(value, 'w') and hasattr(value, 'h'):
            w, h = float(value.w), float(value.h)
        elif hasattr(value, 'x') and hasattr(value, 'y'):
            w, h = float(value.x), float(value.y)
        elif isinstance(value, (tuple, list)) and len(value) >= 2:
            w, h = float(value[0]), float(value[1])
        else:
            return
        _init_lib().scene_node_set_size(self._node_id.encode('utf-8'), w, h)

    @property
    def texture(self):
        return getattr(self, '_texture_ref', None)

    @texture.setter
    def texture(self, value) -> None:
        self._texture_ref = value
        lib = _init_lib()
        if value is None:
            lib.scene_node_set_texture(self._node_id.encode('utf-8'), None)
        elif isinstance(value, str):
            lib.scene_node_set_texture(self._node_id.encode('utf-8'), value.encode('utf-8'))
        elif hasattr(value, '_texture_id'):
            lib.scene_node_set_texture(self._node_id.encode('utf-8'), value._texture_id.encode('utf-8'))

    @property
    def color_blend_factor(self) -> float:
        lib = _init_lib()
        f = ctypes.c_double()
        lib.scene_node_get_color_blend_factor(self._node_id.encode('utf-8'), ctypes.byref(f))
        return f.value

    @color_blend_factor.setter
    def color_blend_factor(self, value: float) -> None:
        _init_lib().scene_node_set_color_blend_factor(self._node_id.encode('utf-8'), float(value))

    @property
    def anchor_point(self) -> Point:
        lib = _init_lib()
        x, y = ctypes.c_double(), ctypes.c_double()
        lib.scene_node_get_anchor_point(self._node_id.encode('utf-8'), ctypes.byref(x), ctypes.byref(y))
        return Point(x.value, y.value)

    @anchor_point.setter
    def anchor_point(self, value: Sequence[float]) -> None:
        ax = value[0] if len(value) > 0 else 0.5
        ay = value[1] if len(value) > 1 else value[0] if len(value) == 1 else 0.5
        _init_lib().scene_node_set_anchor_point(self._node_id.encode('utf-8'), ax, ay)

    @property
    def color(self):
        return _parse_color_universal(getattr(self, '_color', 'white'))

    @color.setter
    def color(self, value) -> None:
        self._color = value
        r, g, b, a = _parse_color_universal(value)
        _init_lib().scene_node_set_sprite_color(self._node_id.encode('utf-8'), r, g, b, a)


class LabelNode(Node):
    """Label node: renders text with a given font."""
    def __init__(self, text='', font=('Helvetica', 20), position=(0, 0), *, z_position: float = 0.0,
                 scale: float = 1.0, x_scale: float = 1.0, y_scale: float = 1.0,
                 alpha: float = 1.0, speed: float = 1.0, parent=None, **kwargs):
        lib = _init_lib()
        if isinstance(text, (int, float)):
            text = str(text)
        font_name = font[0] if isinstance(font, (tuple, list)) and len(font) >= 1 else 'Helvetica'
        font_size = float(font[1]) if isinstance(font, (tuple, list)) and len(font) >= 2 else 20.0
        ptr = lib.scene_create_label_node(text.encode('utf-8'), font_name.encode('utf-8'), font_size)
        self._node_id = _decode_and_free_id(ptr) or ''
        if not self._node_id:
            raise RuntimeError("scene: unable to create LabelNode")
        _node_registry[self._node_id] = self
        self._children: List['Node'] = []
        self._parent: Optional[Any] = None
        self.position = position
        self.z_position = z_position
        if scale != 1.0:
            self.x_scale = float(scale)
            self.y_scale = float(scale)
        else:
            if x_scale != 1.0:
                self.x_scale = float(x_scale)
            if y_scale != 1.0:
                self.y_scale = float(y_scale)
        self.alpha = float(alpha)
        if speed != 1.0:
            self.speed = float(speed)
        if parent is not None:
            parent.add_child(self)
        self._text = text
        self._font = (font_name, font_size)
        if kwargs.get('color'):
            self.color = kwargs['color']
        elif kwargs.get('font_color'):
            self.color = kwargs['font_color']

    @property
    def color(self):
        return _parse_color_universal(getattr(self, '_color', 'white'))

    @color.setter
    def color(self, value) -> None:
        self._color = value
        r, g, b, a = _parse_color_universal(value)
        _init_lib().scene_node_set_label_color(self._node_id.encode('utf-8'), r, g, b, a)

    @property
    def text(self) -> str:
        return getattr(self, '_text', '')

    @text.setter
    def text(self, value: str) -> None:
        self._text = value
        _init_lib().scene_node_set_label_text(self._node_id.encode('utf-8'), value.encode('utf-8'))

    @property
    def font(self) -> Tuple[str, float]:
        return getattr(self, '_font', ('Helvetica', 20))

    @font.setter
    def font(self, value: Tuple[str, float]) -> None:
        name = value[0] if isinstance(value, (tuple, list)) and len(value) >= 1 else 'Helvetica'
        size = float(value[1]) if isinstance(value, (tuple, list)) and len(value) >= 2 else 20.0
        self._font = (name, size)
        _init_lib().scene_node_set_label_font(self._node_id.encode('utf-8'), name.encode('utf-8'), size)

    @property
    def alignment(self) -> Tuple[int, int]:
        return getattr(self, '_alignment', (0, 0))

    @alignment.setter
    def alignment(self, value: Tuple[int, int]) -> None:
        """(horizontal, vertical). horizontal: 0=Center, 1=Left, 2=Right; vertical: 0=Center, 1=Top, 2=Bottom, 3=Baseline"""
        self._alignment = value
        _init_lib().scene_node_set_label_alignment(self._node_id.encode('utf-8'), int(value[0]), int(value[1]))


class ShapeNode(Node):
    """Shape node: SKShapeNode with fill_color, stroke_color, path support."""
    def __init__(self, path=None, fill_color='white', stroke_color='clear', shadow=None,
                 position=(0, 0), *, z_position: float = 0.0,
                 scale: float = 1.0, x_scale: float = 1.0, y_scale: float = 1.0,
                 alpha: float = 1.0, speed: float = 1.0, parent=None, **kwargs):
        lib = _init_lib()
        ptr = lib.scene_create_shape_node()
        self._node_id = _decode_and_free_id(ptr) or ''
        if not self._node_id:
            raise RuntimeError("scene: unable to create ShapeNode")
        _node_registry[self._node_id] = self
        self._children: List['Node'] = []
        self._parent: Optional[Any] = None
        self._path_value = None
        self._shadow = shadow
        self.position = position
        self.z_position = z_position
        if scale != 1.0:
            self.x_scale = float(scale)
            self.y_scale = float(scale)
        else:
            if x_scale != 1.0:
                self.x_scale = float(x_scale)
            if y_scale != 1.0:
                self.y_scale = float(y_scale)
        self.alpha = float(alpha)
        if speed != 1.0:
            self.speed = float(speed)
        if parent is not None:
            parent.add_child(self)
        self.fill_color = fill_color
        self.stroke_color = stroke_color
        if 'line_width' in kwargs:
            self.line_width = kwargs['line_width']
        if 'stroke_width' in kwargs:
            self.line_width = kwargs['stroke_width']
        if path is not None:
            self.path = path

    @property
    def path(self):
        return self._path_value

    @path.setter
    def path(self, value) -> None:
        self._path_value = value
        self._apply_path(value)

    def set_path(self, path) -> None:
        """Set path. Accepts tuples, ui.Path objects, or None."""
        self.path = path

    @staticmethod
    def _center_rect(x, y, w, h):
        """Shift rect so its bounding-box center sits at (0, 0)."""
        return x - (x + w / 2), y - (y + h / 2), w, h

    def _apply_path(self, path) -> None:
        """Internal: apply path to native ShapeNode (auto-centered)."""
        lib = _init_lib()
        nid = self._node_id.encode('utf-8')
        if path is None:
            return
        if isinstance(path, (tuple, list)) and path:
            ptype = path[0] if isinstance(path[0], str) else None
            if ptype == 'rect' and len(path) >= 5:
                x, y, w, h = self._center_rect(float(path[1]), float(path[2]), float(path[3]), float(path[4]))
                cr = float(path[5]) if len(path) >= 6 else 0.0
                lib.scene_shape_node_set_rect_path(nid, x, y, w, h, cr)
            elif ptype == 'oval' and len(path) >= 5:
                x, y, w, h = self._center_rect(float(path[1]), float(path[2]), float(path[3]), float(path[4]))
                lib.scene_shape_node_set_oval_path(nid, x, y, w, h)
            elif ptype == 'line' and len(path) >= 5:
                x1, y1 = float(path[1]), float(path[2])
                x2, y2 = float(path[3]), float(path[4])
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                lib.scene_shape_node_set_line_path(nid, x1 - cx, y1 - cy, x2 - cx, y2 - cy)
            return
        if hasattr(path, '_scene_path_info'):
            info = path._scene_path_info
            if info[0] == 'rect':
                x, y, w, h = self._center_rect(float(info[1]), float(info[2]), float(info[3]), float(info[4]))
                cr = float(info[5]) if len(info) >= 6 else 0.0
                lib.scene_shape_node_set_rect_path(nid, x, y, w, h, cr)
            elif info[0] == 'oval':
                x, y, w, h = self._center_rect(float(info[1]), float(info[2]), float(info[3]), float(info[4]))
                lib.scene_shape_node_set_oval_path(nid, x, y, w, h)
            return
        # If it has a _scene_path_commands (custom path), serialize to command string
        if hasattr(path, '_scene_path_commands'):
            cmd_str = ' '.join(str(c) for c in path._scene_path_commands)
            lib.scene_shape_node_set_custom_path(nid, cmd_str.encode('utf-8'))
            return
        # Try to detect ui.Path by class name as fallback
        cls_name = type(path).__name__
        if cls_name == 'Path':
            pass  # ui.Path without _scene_path_info — can't extract geometry, skip silently

    @property
    def line_width(self) -> float:
        lib = _init_lib()
        w = ctypes.c_double()
        lib.scene_shape_node_get_line_width(self._node_id.encode('utf-8'), ctypes.byref(w))
        return w.value

    @line_width.setter
    def line_width(self, value: float) -> None:
        _init_lib().scene_shape_node_set_line_width(self._node_id.encode('utf-8'), float(value))

    @property
    def stroke_width(self) -> float:
        return self.line_width

    @stroke_width.setter
    def stroke_width(self, value: float) -> None:
        self.line_width = value

    @property
    def fill_color(self):
        return _parse_color_universal(getattr(self, '_fill_color', 'white'))

    @fill_color.setter
    def fill_color(self, value) -> None:
        self._fill_color = value
        r, g, b, a = _parse_color_universal(value)
        _init_lib().scene_node_set_shape_fill_color(self._node_id.encode('utf-8'), r, g, b, a)

    @property
    def stroke_color(self):
        return _parse_color_universal(getattr(self, '_stroke_color', 'clear'))

    @stroke_color.setter
    def stroke_color(self, value) -> None:
        self._stroke_color = value
        r, g, b, a = _parse_color_universal(value)
        _init_lib().scene_node_set_shape_stroke_color(self._node_id.encode('utf-8'), r, g, b, a)

    @property
    def shadow(self):
        """4-tuple of (color, x_offset, y_offset, radius) or None."""
        return self._shadow

    @shadow.setter
    def shadow(self, value) -> None:
        self._shadow = value


class EffectNode(Node):
    """An EffectNode applies post-processing effects to its children via a custom Shader."""
    def __init__(self, position=(0, 0), *, z_position: float = 0.0,
                 scale: float = 1.0, x_scale: float = 1.0, y_scale: float = 1.0,
                 alpha: float = 1.0, speed: float = 1.0, parent=None, **kwargs):
        super().__init__(position=position, z_position=z_position, scale=scale,
                         x_scale=x_scale, y_scale=y_scale, alpha=alpha, parent=parent)
        if speed != 1.0:
            self.speed = float(speed)
        self._effects_enabled = True
        self._crop_rect = None

    @property
    def effects_enabled(self) -> bool:
        return self._effects_enabled

    @effects_enabled.setter
    def effects_enabled(self, value: bool) -> None:
        self._effects_enabled = bool(value)

    @property
    def crop_rect(self):
        return self._crop_rect

    @crop_rect.setter
    def crop_rect(self, value) -> None:
        self._crop_rect = value


class EmitterNode(Node):
    """Emitter node for particle effects."""
    def __init__(self, file_named=None, position=(0, 0), *, z_position: float = 0.0,
                 scale: float = 1.0, x_scale: float = 1.0, y_scale: float = 1.0,
                 alpha: float = 1.0, speed: float = 1.0, parent=None, **kwargs):
        lib = _init_lib()
        name_b = file_named.encode('utf-8') if file_named else None
        ptr = lib.scene_create_emitter_node(name_b)
        self._node_id = _decode_and_free_id(ptr) or ''
        if not self._node_id:
            raise RuntimeError("scene: unable to create EmitterNode")
        _node_registry[self._node_id] = self
        self._children: List['Node'] = []
        self._parent: Optional[Any] = None
        self.position = position
        self.z_position = z_position
        if scale != 1.0:
            self.x_scale = float(scale)
            self.y_scale = float(scale)
        else:
            if x_scale != 1.0:
                self.x_scale = float(x_scale)
            if y_scale != 1.0:
                self.y_scale = float(y_scale)
        self.alpha = float(alpha)
        if speed != 1.0:
            self.speed = float(speed)
        if parent is not None:
            parent.add_child(self)


class Action:
    """Action factory. Action.move_to(x, y, duration, timing)."""

    def __init__(self):
        self._action_id = ''
        self.duration = 0.0
        self.timing_mode = TIMING_LINEAR

    @staticmethod
    def _make(action_id: str, duration: float = 0.0, timing_mode: int = TIMING_LINEAR) -> 'Action':
        a = Action()
        a._action_id = action_id
        a.duration = duration
        a.timing_mode = timing_mode
        return a

    @staticmethod
    def move_to(x: float, y: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_move_to(float(x), float(y), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def move_by(dx: float, dy: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_move_by(float(dx), float(dy), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def _flatten_actions(actions):
        """Flatten args: supports Action.sequence(a, b, c) and Action.sequence([a, b, c])."""
        if len(actions) == 1 and isinstance(actions[0], (list, tuple)):
            return list(actions[0])
        return list(actions)

    @staticmethod
    def sequence(*actions: 'Action') -> 'Action':
        flat = Action._flatten_actions(actions)
        if not flat:
            return Action._make('')
        if len(flat) == 1:
            return flat[0]
        lib = _init_lib()
        ids_str = ','.join(getattr(ax, '_action_id', '') for ax in flat if getattr(ax, '_action_id', ''))
        if not ids_str:
            return Action._make('')
        ptr = lib.scene_action_sequence(ids_str.encode('utf-8'))
        return Action._make(_decode_and_free_id(ptr) or '')

    @staticmethod
    def group(*actions: 'Action') -> 'Action':
        flat = Action._flatten_actions(actions)
        if not flat:
            return Action._make('')
        if len(flat) == 1:
            return flat[0]
        lib = _init_lib()
        ids_str = ','.join(getattr(ax, '_action_id', '') for ax in flat if getattr(ax, '_action_id', ''))
        if not ids_str:
            return Action._make('')
        ptr = lib.scene_action_group(ids_str.encode('utf-8'))
        return Action._make(_decode_and_free_id(ptr) or '')

    @staticmethod
    def repeat(action: 'Action', count: int) -> 'Action':
        if not getattr(action, '_action_id', ''):
            return action
        lib = _init_lib()
        ptr = lib.scene_action_repeat(action._action_id.encode('utf-8'), int(count))
        return Action._make(_decode_and_free_id(ptr) or action._action_id)

    @staticmethod
    def repeat_forever(action: 'Action') -> 'Action':
        return Action.repeat(action, 0)

    @staticmethod
    def wait(duration: float) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_wait(float(duration))
        return Action._make(_decode_and_free_id(ptr) or '', duration)

    @staticmethod
    def remove() -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_remove()
        return Action._make(_decode_and_free_id(ptr) or '')

    @staticmethod
    def rotate_to(angle: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_rotate_to(float(angle), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def rotate_by(angle: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_rotate_by(float(angle), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def scale_to(scale: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_scale_to(float(scale), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def scale_by(scale: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_scale_by(float(scale), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def scale_x_to(scale: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_scale_x_to(float(scale), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def scale_y_to(scale: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_scale_y_to(float(scale), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def fade_to(alpha: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_fade_to(float(alpha), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def fade_by(alpha: float, duration: float = 0.5, timing_mode: int = TIMING_LINEAR) -> 'Action':
        lib = _init_lib()
        ptr = lib.scene_action_fade_by(float(alpha), float(duration), int(timing_mode))
        return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)

    @staticmethod
    def set_uniform(name: str, value, duration: float = 0.0, timing_mode: int = TIMING_LINEAR) -> 'Action':
        """Animate a shader uniform to a new value over duration."""
        lib = _init_lib()
        if isinstance(value, (int, float)):
            ptr = lib.scene_action_set_uniform(name.encode('utf-8'), float(value), float(duration), int(timing_mode))
            return Action._make(_decode_and_free_id(ptr) or '', duration, timing_mode)
        return Action._make('')

    @staticmethod
    def call(callback: Any, duration: float = 0.0, scene: Optional['Scene'] = None) -> 'Action':
        """Run callable when action runs.
        Without duration: callback() called once (no args).
        With duration: callback(node, progress) called every frame over duration."""
        if not callable(callback):
            return Action._make('')
        lib = _init_lib()
        scene_obj = scene
        if scene_obj is None:
            scene_obj = _current_run_scene or next(iter(_scene_registry.values()), None)
        if scene_obj is None:
            return Action._make('')
        cb_id = str(uuid.uuid4())
        scene_obj._action_callbacks[cb_id] = callback
        if duration > 0:
            ptr = lib.scene_action_call_with_duration(
                scene_obj._scene_callback_id.encode('utf-8'),
                cb_id.encode('utf-8'),
                float(duration)
            )
        else:
            ptr = lib.scene_action_call(scene_obj._scene_callback_id.encode('utf-8'), cb_id.encode('utf-8'))
        return Action._make(_decode_and_free_id(ptr) or '', duration)


# ==================== 导出 scene_drawing（Pythonista 兼容：scene.fill / scene.rect 等）
# 延迟导入避免循环依赖；首次访问后缓存到 globals()，后续直接命中无需再走 __getattr__
_drawing_names = frozenset((
    'background', 'fill', 'no_fill', 'no_stroke', 'no_tint', 'stroke', 'stroke_weight',
    'rect', 'ellipse', 'line', 'image', 'text', 'tint',
    'translate', 'rotate', 'scale', 'push_matrix', 'pop_matrix',
    'blend_mode', 'use_shader', 'load_image', 'load_image_file', 'load_pil_image',
    'render_text', 'unload_image', 'image_quad', 'triangle_strip',
))

def __getattr__(name: str) -> Any:
    if name in _drawing_names:
        import scene_drawing as _d
        fn = getattr(_d, name)
        globals()[name] = fn
        return fn
    raise AttributeError(f"module 'scene' has no attribute '{name}'")
