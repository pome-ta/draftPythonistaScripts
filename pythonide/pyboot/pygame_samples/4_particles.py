# Particle System
#
# Demonstrates:
#   - Touch-driven particle emission
#   - Alpha-blended trails and gravity
#   - Simple particle lifetime updates
#
# Touch and drag to emit colorful particles.

import math
import random

import pygame


def emit(particles: list[dict], x: float, y: float, count: int = 30) -> None:
    for _ in range(count):
        angle = random.uniform(0, 2 * math.pi)
        speed = random.uniform(2, 10)
        hue = random.randint(0, 360)
        color = pygame.Color(0)
        color.hsla = (hue, 100, 60, 100)
        particles.append(
            {
                "x": x,
                "y": y,
                "vx": math.cos(angle) * speed,
                "vy": math.sin(angle) * speed - 3,
                "r": random.uniform(3, 8),
                "life": 1.0,
                "decay": random.uniform(0.008, 0.025),
                "color": color,
            }
        )


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((0, 0))
    width, height = screen.get_size()
    trail = pygame.Surface((width, height), pygame.SRCALPHA)
    particles: list[dict] = []
    clock = pygame.time.Clock()
    running = True

    try:
        while running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.FINGERDOWN:
                    emit(particles, event.x * width, event.y * height, 40)
                elif event.type == pygame.FINGERMOTION:
                    emit(particles, event.x * width, event.y * height, 8)

            trail.fill((0, 0, 0, 25))
            screen.blit(trail, (0, 0))

            alive: list[dict] = []
            for particle in particles:
                particle["vy"] += 0.15
                particle["x"] += particle["vx"]
                particle["y"] += particle["vy"]
                particle["life"] -= particle["decay"]
                if particle["life"] <= 0:
                    continue
                alive.append(particle)
                alpha = int(255 * particle["life"])
                radius = max(1, int(particle["r"] * particle["life"]))
                color = particle["color"]
                pygame.draw.circle(
                    screen,
                    (color.r, color.g, color.b, alpha),
                    (int(particle["x"]), int(particle["y"])),
                    radius,
                )

            particles[:] = alive
            pygame.display.flip()
            clock.tick(60)
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
