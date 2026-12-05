"""Manual smoke test for PythonIDE's native turtle backend.

Run this file inside the app. Expected behavior:
- A native full-screen turtle canvas opens.
- It draws a filled star, a spiral, arcs, multi-turtle shapes, stamps, and text.
- Tap the canvas to place orange dots.
- Use arrow keys on a hardware keyboard to move/turn the magenta turtle.
- A green timer dot appears near the top after about 1 second.
"""

import sys
from turtle import *


print("turtle module:", sys.modules["turtle"].__file__)
print("_tkinter loaded:", "_tkinter" in sys.modules)


def draw_star(pen, size):
    pen.begin_fill()
    for _ in range(5):
        pen.forward(size)
        pen.right(144)
    pen.end_fill()


def draw_polygon(pen, sides, size):
    for _ in range(sides):
        pen.forward(size)
        pen.left(360 / sides)


screen = Screen()
screen.title("Native Turtle Manual Test")
screen.setup(width=0.95, height=0.9)
screen.bgcolor("#101820")
screen.setworldcoordinates(-360, -640, 360, 640)
screen.tracer(0, 0)

# Filled shape + write.
star = Turtle(visible=False)
star.speed(0)
star.penup()
star.goto(-260, 120)
star.pendown()
star.pensize(3)
star.color("#ffd166", "#ef476f")
draw_star(star, 170)

label = Turtle(visible=False)
label.penup()
label.goto(0, -560)
label.color("white")
label.write(
    "Tap to draw dots. Arrow keys move the magenta turtle. Close button exits.",
    align="center",
    font=("Arial", 15, "normal"),
)

# Spiral with tracer(0) batch rendering.
spiral = Turtle(visible=False)
spiral.speed(0)
spiral.penup()
spiral.goto(120, 35)
spiral.pendown()
spiral.pensize(2)
colors = ["cyan", "turquoise", "white", "#8ecae6"]
for i in range(110):
    spiral.pencolor(colors[i % len(colors)])
    spiral.forward(i * 1.6)
    spiral.right(91)

# Circle and arc semantics.
arc = Turtle(visible=False)
arc.speed(0)
arc.penup()
arc.goto(-300, -100)
arc.setheading(0)
arc.pendown()
arc.color("#06d6a0")
arc.pensize(4)
arc.circle(55)
arc.circle(-55, 180)
arc.penup()
arc.forward(140)
arc.pendown()
arc.circle(75, 270, steps=24)

# Multiple turtles.
square = Turtle(visible=False)
square.speed(0)
square.penup()
square.goto(210, 140)
square.pendown()
square.color("#ff6b6b")
square.pensize(3)
draw_polygon(square, 4, 80)

triangle = Turtle(visible=False)
triangle.speed(0)
triangle.penup()
triangle.goto(250, -120)
triangle.pendown()
triangle.color("#4cc9f0")
triangle.pensize(3)
draw_polygon(triangle, 3, 100)

# Stamp and undo: the second line should be undone, while the first remains.
undo_pen = Turtle(visible=False)
undo_pen.speed(0)
undo_pen.penup()
undo_pen.goto(-40, 170)
undo_pen.pendown()
undo_pen.color("white")
undo_pen.forward(80)
undo_pen.left(90)
undo_pen.forward(50)
undo_pen.undo()
undo_pen.stamp()

# Interactive turtle.
driver = Turtle()
driver.shape("turtle")
driver.color("magenta")
driver.pensize(3)
driver.penup()
driver.goto(0, 0)
driver.pendown()


def move_driver():
    driver.forward(24)
    update()


def turn_left():
    driver.left(20)
    update()


def turn_right():
    driver.right(20)
    update()


def tap_dot(x, y):
    dotter = Turtle(visible=False)
    dotter.penup()
    dotter.goto(x, y)
    dotter.dot(18, "orange")
    update()
    print("tap:", round(x, 1), round(y, 1))


def timer_mark():
    timer = Turtle(visible=False)
    timer.penup()
    timer.goto(0, 560)
    timer.dot(22, "#06d6a0")
    timer.color("#06d6a0")
    timer.write("timer ok", align="center", font=("Arial", 14, "normal"))
    update()
    print("timer callback ok")


screen.onclick(tap_dot)
screen.onkey(move_driver, "Up")
screen.onkey(turn_left, "Left")
screen.onkey(turn_right, "Right")
screen.ontimer(timer_mark, 1000)
screen.listen()
screen.update()
done()
