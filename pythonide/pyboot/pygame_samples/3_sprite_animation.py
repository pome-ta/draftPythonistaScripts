# PythonIDE Pygame 示例：精灵动画
#
# 展示能力：
#   - 自动下载 sprite sheet
#   - 切分精灵图帧并循环播放
#   - pygame.transform 缩放、翻转
#   - 过程生成音效，不依赖额外音频文件
#
# 素材：
#   Sprite by Fry (CC0) - https://opengameart.org

from __future__ import annotations

from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
import math
import struct

import pygame


APP_TITLE = "PythonIDE 精灵动画"
SPRITE_URL = "https://opengameart.org/sites/default/files/player_41.png"
SPRITE_NAME = "pythonide_hero_sprite_sheet.png"
LICENSE_NOTE = "Sprite by Fry (CC0)"

COLS = 4
ROWS = 3
FRAME_W = 40
FRAME_H = 64
FRAME_TIME_MS = 140
BG = (248, 246, 242)
INK = (24, 28, 36)
MUTED = (98, 104, 118)


def ensure_sprite_sheet() -> Path:
    target = Path(__file__).resolve().with_name(SPRITE_NAME)
    if target.exists() and target.stat().st_size > 0:
        print(f"使用本地精灵图: {target}")
        return target

    print(f"正在下载精灵图: {SPRITE_URL}")
    request = Request(
        SPRITE_URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 "
                "Mobile/15E148 Safari/604.1"
            )
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            data = response.read()
    except URLError as exc:
        raise RuntimeError(f"下载精灵图失败: {exc.reason}") from exc

    target.write_bytes(data)
    print(f"已保存: {target.name} ({len(data)} bytes)")
    print(LICENSE_NOTE)
    return target


def slice_frames(sheet: pygame.Surface) -> list[list[pygame.Surface]]:
    frames: list[list[pygame.Surface]] = []
    for row in range(ROWS):
        row_frames: list[pygame.Surface] = []
        for col in range(COLS):
            rect = pygame.Rect(col * FRAME_W, row * FRAME_H, FRAME_W, FRAME_H)
            row_frames.append(sheet.subsurface(rect).copy())
        frames.append(row_frames)
    return frames


def make_tone(freq: float, duration: float = 0.08, volume: float = 0.12) -> pygame.mixer.Sound | None:
    if not pygame.mixer.get_init():
        return None

    rate = 48000
    n = int(rate * duration)
    samples = b"".join(
        struct.pack(
            "<h",
            int(volume * 32767 * math.sin(2 * math.pi * freq * i / rate) * (1 - i / n)),
        )
        for i in range(n)
    )
    header = struct.pack("<4sI4s", b"RIFF", 36 + len(samples), b"WAVE")
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, rate, rate * 2, 2, 16)
    data = struct.pack("<4sI", b"data", len(samples)) + samples
    return pygame.mixer.Sound(buffer=header + fmt + data)


def build_animation(sheet: pygame.Surface, screen: pygame.Surface) -> dict[str, list[pygame.Surface]]:
    frames = slice_frames(sheet)
    left_walk = [frames[1][i] for i in range(COLS)]
    right_walk = [pygame.transform.flip(frame, True, False) for frame in left_walk]

    scale = max(2, min(screen.get_width() // 6, screen.get_height() // 5) // max(FRAME_W, FRAME_H))
    scaled_size = (FRAME_W * scale, FRAME_H * scale)
    return {
        "right": [pygame.transform.scale(frame, scaled_size) for frame in right_walk],
        "left": [pygame.transform.scale(frame, scaled_size) for frame in left_walk],
    }


def main() -> None:
    sheet_path = ensure_sprite_sheet()
    pygame.init()
    pygame.display.set_caption(APP_TITLE)

    try:
        pygame.mixer.init()
    except pygame.error as exc:
        print(f"音频初始化失败，动画仍会继续: {exc}")

    screen = pygame.display.set_mode((0, 0), pygame.RESIZABLE)
    font = pygame.font.SysFont("Noto Sans CJK SC,PingFang SC,Microsoft YaHei", 30)
    small = pygame.font.SysFont("Noto Sans CJK SC,PingFang SC,Microsoft YaHei", 22)
    clock = pygame.time.Clock()
    bounce_sound = make_tone(160)

    try:
        sheet = pygame.image.load(str(sheet_path)).convert_alpha()
        animations = build_animation(sheet, screen)
        frame_index = 0
        frame_timer = 0
        x = screen.get_width() // 2
        y = screen.get_height() // 2
        vx = 4

        running = True
        while running:
            dt = clock.tick(60)
            frame_timer += dt

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False
                elif event.type == pygame.VIDEORESIZE:
                    screen = pygame.display.get_surface() or screen
                    animations = build_animation(sheet, screen)
                    y = screen.get_height() // 2

            if frame_timer >= FRAME_TIME_MS:
                frame_timer = 0
                frame_index = (frame_index + 1) % COLS

            x += vx
            direction = "right" if vx > 0 else "left"
            sprite = animations[direction][frame_index]
            sprite_rect = sprite.get_rect(center=(x, y))
            margin = sprite_rect.width // 2 + 18

            if x < margin:
                x = margin
                vx = abs(vx)
                if bounce_sound:
                    bounce_sound.play()
            elif x > screen.get_width() - margin:
                x = screen.get_width() - margin
                vx = -abs(vx)
                if bounce_sound:
                    bounce_sound.play()

            screen.fill(BG)
            title = font.render(APP_TITLE, True, INK)
            note = small.render("自动切帧 · 缩放 · 翻转 · 可选音效", True, MUTED)
            credit = small.render(LICENSE_NOTE, True, MUTED)
            screen.blit(sprite, sprite_rect)
            screen.blit(title, title.get_rect(midbottom=(screen.get_width() // 2, screen.get_height() - 58)))
            screen.blit(note, note.get_rect(midbottom=(screen.get_width() // 2, screen.get_height() - 34)))
            screen.blit(credit, credit.get_rect(midbottom=(screen.get_width() // 2, screen.get_height() - 12)))
            pygame.display.flip()
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
