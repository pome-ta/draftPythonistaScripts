"""
Aurora Pro Monitor Station
──────────────────────────
A showcase MiniApp demonstrating Beast Mode capabilities:

  1. Real-time 500-bar waveform driven by AuroraSliderGroup (Beast Mode)
  2. Navigator-based drill-down to a camera capture page
  3. Live performance counter in a persistent footer label
  4. Dark-mode adaptive palette with glass-style surfaces

Requires: aurora, aurora_toolkit, aurora_system, appui
"""

from __future__ import annotations

import appui
import ctypes
import math
import random
import sys
import threading
import time

import aurora
import aurora_system
from aurora_toolkit import (
    AuroraSliderGroup,
    AuroraLabel,
    AuroraNavigator,
    frame_batch,
    safe_ffi,
)

# ═══════════════════════════════════════════════════════════════════
#  Constants
# ═══════════════════════════════════════════════════════════════════

NUM_BARS       = 500
FRAME_INTERVAL = 1.0 / 60.0

_ACCENT        = "#00E5FF"
_SURFACE       = "#1A1A2E"
_SURFACE_CARD  = "#16213E"
_TEXT_PRIMARY   = "#E0E0E0"
_TEXT_SECONDARY = "#7F8C8D"
_RED           = "#FF6B6B"
_GREEN         = "#00E676"
_YELLOW        = "#FFEE58"
_PURPLE        = "#BB86FC"

# ═══════════════════════════════════════════════════════════════════
#  App State
# ═══════════════════════════════════════════════════════════════════

state = appui.State(
    page="home",
    running=False,
    frame_count=0,
    avg_us=0.0,
    p99_us=0.0,
    fps_label="— µs",
    ax=0.0, ay=0.0, az=0.0,
    gx=0.0, gy=0.0, gz=0.0,
    camera_ready=False,
    camera_path="",
    capture_count=0,
    kb_height=0.0,
    selected_channel="Accel X",
)

# ═══════════════════════════════════════════════════════════════════
#  Aurora Components (Beast Mode)
# ═══════════════════════════════════════════════════════════════════

bar_group: AuroraSliderGroup | None = None
perf_label: AuroraLabel | None = None

_bound = False
_engine_thread: threading.Thread | None = None
_stop_event = threading.Event()

_frame_times: list[float] = []
_MAX_HISTORY = 120

_wave_buf = [0.0] * NUM_BARS
_wave_idx = 0


def _ensure_bound():
    global bar_group, perf_label, _bound
    if _bound:
        return
    if not aurora.is_active():
        aurora.activate()
    time.sleep(0.1)

    bar_group = AuroraSliderGroup("monitor.bar", NUM_BARS)
    bar_group.bind()

    perf_label = AuroraLabel("monitor.perf", text="— µs")
    perf_label.bind()

    aurora_system.system_state_setup()
    _bound = True


# ═══════════════════════════════════════════════════════════════════
#  Sensor Simulation
# ═══════════════════════════════════════════════════════════════════

def _simulate_sensors(t: float):
    state.ax = math.sin(t * 2.3) * 0.8 + random.gauss(0, 0.05)
    state.ay = math.cos(t * 1.7) * 0.6 + random.gauss(0, 0.04)
    state.az = math.sin(t * 3.1 + 1.0) * 0.4 + random.gauss(0, 0.03)
    state.gx = math.sin(t * 4.0) * 1.5 + random.gauss(0, 0.1)
    state.gy = math.cos(t * 3.3) * 1.2 + random.gauss(0, 0.08)
    state.gz = math.sin(t * 5.7 + 2.0) * 0.9 + random.gauss(0, 0.06)


# ═══════════════════════════════════════════════════════════════════
#  Engine Loop — Beast Mode waveform at 60 Hz
# ═══════════════════════════════════════════════════════════════════

def _engine_loop():
    global _wave_idx
    _ensure_bound()

    t_start = time.monotonic()
    vals = (ctypes.c_double * NUM_BARS)()
    channel_map = {
        "Accel X": "ax", "Accel Y": "ay", "Accel Z": "az",
        "Gyro X": "gx", "Gyro Y": "gy", "Gyro Z": "gz",
    }

    while not _stop_event.is_set():
        t = time.monotonic() - t_start
        _simulate_sensors(t)

        attr = channel_map.get(state.selected_channel, "ax")
        sample = getattr(state, attr, 0.0)

        _wave_buf[_wave_idx % NUM_BARS] = sample
        _wave_idx += 1

        for i in range(NUM_BARS):
            raw = _wave_buf[(_wave_idx - NUM_BARS + i) % NUM_BARS]
            vals[i] = max(0.0, min(1.0, (raw + 2.0) / 4.0))

        t0 = time.perf_counter_ns()
        if bar_group:
            bar_group.update_all_fast(vals)
        elapsed_us = (time.perf_counter_ns() - t0) / 1000.0

        _frame_times.append(elapsed_us)
        if len(_frame_times) > _MAX_HISTORY:
            _frame_times.pop(0)

        avg = sum(_frame_times) / len(_frame_times)
        state.avg_us = avg
        state.frame_count += 1

        st = sorted(_frame_times)
        state.p99_us = st[min(int(len(st) * 0.99), len(st) - 1)]

        txt = f"{avg:.0f} µs avg · p99 {state.p99_us:.0f} µs · {state.frame_count} fr"
        state.fps_label = txt
        if perf_label and aurora.is_active():
            safe_ffi(aurora.set_string, perf_label.handle,
                     aurora.PROP_TEXT_CONTENT, txt)

        time.sleep(FRAME_INTERVAL)


def _start_engine():
    global _engine_thread
    if state.running:
        return
    state.running = True
    _stop_event.clear()
    _engine_thread = threading.Thread(target=_engine_loop, daemon=True)
    _engine_thread.start()


def _stop_engine():
    global _engine_thread
    if not state.running:
        return
    _stop_event.set()
    state.running = False
    if _engine_thread:
        _engine_thread.join(timeout=2.0)
        _engine_thread = None


# ═══════════════════════════════════════════════════════════════════
#  Callbacks (decorator syntax)
# ═══════════════════════════════════════════════════════════════════

@aurora_system.on_camera_result
def _handle_camera(path: str):
    state.camera_path = path
    state.capture_count += 1


@aurora_system.on_keyboard_height
def _handle_keyboard(height: float):
    state.kb_height = height


@aurora_system.on_style_change
def _handle_style(style: str):
    pass


# ═══════════════════════════════════════════════════════════════════
#  Navigation
# ═══════════════════════════════════════════════════════════════════

def _go_camera():
    state.page = "camera"
    if not state.camera_ready:
        aurora_system.camera_setup("back")
        state.camera_ready = True


def _go_home():
    state.page = "home"


def _do_capture():
    aurora_system.camera_capture(callback=_handle_camera)


# ═══════════════════════════════════════════════════════════════════
#  UI Helpers
# ═══════════════════════════════════════════════════════════════════

def _bar_view(frac, color):
    h = max(2, int(abs(frac) * 40 + 2))
    return (appui.RoundedRectangle(corner_radius=1)
            .fill(color)
            .frame(width=1, height=h))


def _build_waveform():
    bars = []
    for i in range(NUM_BARS):
        raw = _wave_buf[i] if i < len(_wave_buf) else 0.0
        color = _ACCENT if raw >= 0 else _RED
        bars.append(_bar_view(raw, color))
    return appui.HStack(bars, spacing=0).frame(height=50)


def _sensor_card(name, val, color):
    selected = state.selected_channel == name
    bg = color if selected else _SURFACE_CARD
    opacity = 0.15 if selected else 1.0
    return (
        appui.VStack([
            appui.Text(name).font("caption2")
                .foreground_color(_TEXT_SECONDARY),
            appui.Text(f"{val:+.3f}").font("system", size=13)
                .foreground_color(color).bold(),
        ], spacing=2)
        .padding(8)
        .frame(max_width=".infinity")
        .background(color=bg, corner_radius=8, opacity=opacity)
        .overlay(
            appui.RoundedRectangle(corner_radius=8)
                .stroke(color if selected else "clear", line_width=1.5)
        )
        .on_tap(lambda n=name: setattr(state, "selected_channel", n))
    )


def _sensor_grid():
    channels = [
        ("Accel X", state.ax, _ACCENT),
        ("Accel Y", state.ay, _GREEN),
        ("Accel Z", state.az, _YELLOW),
        ("Gyro X",  state.gx, _PURPLE),
        ("Gyro Y",  state.gy, _RED),
        ("Gyro Z",  state.gz, _ACCENT),
    ]
    row1 = appui.HStack(
        [_sensor_card(*c) for c in channels[:3]], spacing=8)
    row2 = appui.HStack(
        [_sensor_card(*c) for c in channels[3:]], spacing=8)
    return appui.VStack([row1, row2], spacing=8)


def _perf_footer():
    return (
        appui.HStack([
            appui.Image(system_name="speedometer")
                .foreground_color(_ACCENT).font("caption"),
            appui.Text(state.fps_label).font("caption")
                .foreground_color(_TEXT_SECONDARY),
            appui.Spacer(),
            appui.Text(f"kb: {state.kb_height:.0f}").font("caption2")
                .foreground_color(_TEXT_SECONDARY),
        ])
        .padding(8)
        .background(color=_SURFACE_CARD, corner_radius=8)
    )


# ═══════════════════════════════════════════════════════════════════
#  Home Page
# ═══════════════════════════════════════════════════════════════════

def _build_home():
    header = appui.HStack([
        appui.VStack([
            appui.Text("Aurora Monitor").font("title2").bold()
                .foreground_color(_TEXT_PRIMARY),
            appui.Text("Beast Mode · 500 bars @ 60 Hz")
                .font("caption").foreground_color(_TEXT_SECONDARY),
        ], spacing=2),
        appui.Spacer(),
        appui.Image(system_name="antenna.radiowaves.left.and.right")
            .foreground_color(_ACCENT).font("title2"),
    ])

    waveform_card = (
        appui.VStack([
            appui.HStack([
                appui.Text("WAVEFORM").font("caption2").bold()
                    .foreground_color(_TEXT_SECONDARY),
                appui.Spacer(),
                appui.Text(state.selected_channel).font("caption2")
                    .foreground_color(_ACCENT),
            ]),
            _build_waveform(),
        ], spacing=4)
        .padding(12)
        .background(color=_SURFACE_CARD, corner_radius=12)
    )

    channel_title = (appui.Text("SENSOR CHANNELS").font("caption2")
                     .bold().foreground_color(_TEXT_SECONDARY))

    controls = appui.HStack([
        appui.Button(
            "Stop" if state.running else "Start",
            action=lambda: _stop_engine() if state.running else _start_engine(),
        ).button_style("bordered_prominent")
         .tint(_RED if state.running else _GREEN),
        appui.Button("Camera", action=_go_camera)
            .button_style("bordered").tint(_PURPLE),
    ], spacing=12)

    return (
        appui.VStack([
            header,
            waveform_card,
            channel_title,
            _sensor_grid(),
            controls,
            appui.Spacer(),
            _perf_footer(),
        ], spacing=12)
        .padding()
        .background(color=_SURFACE)
    )


# ═══════════════════════════════════════════════════════════════════
#  Camera Page
# ═══════════════════════════════════════════════════════════════════

def _build_camera():
    nav_bar = appui.HStack([
        appui.Button("Back", action=_go_home)
            .foreground_color(_ACCENT),
        appui.Spacer(),
        appui.Text("Camera").font("headline").bold()
            .foreground_color(_TEXT_PRIMARY),
        appui.Spacer(),
        appui.Text(f"#{state.capture_count}").font("caption")
            .foreground_color(_TEXT_SECONDARY),
    ])

    cap_name = (state.camera_path.split("/")[-1]
                if state.camera_path else "Tap Capture to take a photo")

    viewfinder = appui.ZStack([
        appui.RoundedRectangle(corner_radius=16)
            .fill("#0D0D0D").frame(height=300),
        appui.VStack([
            appui.Image(system_name="camera.viewfinder")
                .font("system", size=48).foreground_color(_ACCENT),
            appui.Text(cap_name).font("caption")
                .foreground_color(_TEXT_SECONDARY),
        ], spacing=8),
    ])

    capture_btn = (appui.Button("Capture", action=_do_capture)
                   .button_style("bordered_prominent").tint(_RED))

    last_capture = (
        appui.VStack([
            appui.HStack([
                appui.Image(system_name="photo.fill")
                    .foreground_color(_GREEN),
                appui.Text("Last Capture").font("subheadline").bold()
                    .foreground_color(_TEXT_PRIMARY),
            ], spacing=6),
            appui.Text(
                state.camera_path if state.camera_path else "No capture yet"
            ).font("caption2").foreground_color(_TEXT_SECONDARY)
             .line_limit(2),
        ], spacing=4)
        .padding(12)
        .background(color=_SURFACE_CARD, corner_radius=12)
    )

    return (
        appui.VStack([
            nav_bar,
            viewfinder,
            capture_btn,
            last_capture,
            appui.Spacer(),
            _perf_footer(),
        ], spacing=16)
        .padding()
        .background(color=_SURFACE)
    )


# ═══════════════════════════════════════════════════════════════════
#  Root Body
# ═══════════════════════════════════════════════════════════════════

def body():
    if state.page == "camera":
        return _build_camera()
    return _build_home()


# ═══════════════════════════════════════════════════════════════════
#  Launch
# ═══════════════════════════════════════════════════════════════════

appui.run(body, state=state, presentation="sheet")
