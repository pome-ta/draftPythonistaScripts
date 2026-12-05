"""Animated manual test for PythonIDE's native turtle backend.

Run this file inside the app.

Expected behavior:
- Only one cyan turtle cursor is visible while the initial drawing runs.
- The cursor moves step by step and leaves lines behind; the drawing should not
  appear all at once.
- After the initial drawing, tap anywhere to add an orange dot.
- A green timer dot appears near the top after about 1 second.
"""

import math
import sys
import time
from turtle import *


print("turtle module:", sys.modules["turtle"].__file__)
print("_tkinter loaded:", "_tkinter" in sys.modules)

screen = Screen()
screen.title("Native Turtle Animation Test")
screen.setup(width=0.95, height=0.9)
screen.setworldcoordinates(-240, -430, 240, 430)
screen.bgcolor("#101820")
screen.tracer(1, 18)

pen = Turtle()
pen.color("#4cc9f0")
pen.pensize(3)
pen.speed(3)
pen.penup()
pen.goto(-150, 120)
pen.pendown()

# Draw a star step by step.
pen.fillcolor("#ef476f")
pen.begin_fill()
for _ in range(5):
    pen.forward(110)
    pen.right(144)
pen.end_fill()

time.sleep(0.25)

# Move to the right and draw a visible arc in small steps.
pen.penup()
pen.goto(65, -80)
pen.setheading(90)
pen.pendown()
pen.color("#06d6a0")
pen.pensize(5)

radius = 75
steps = 42
extent = 270
for _ in range(steps):
    pen.circle(radius, extent / steps, steps=2)

time.sleep(0.25)

# Test pen up/down and write.
pen.penup()
pen.goto(0, -300)
pen.color("white")
pen.write("Animation done. Tap to add orange dots.", align="center", font=("Arial", 14, "normal"))
pen.goto(0, 0)
pen.color("magenta")
pen.pendown()


def tap_dot(x, y):
    dotter = Turtle(visible=False)
    dotter.penup()
    dotter.goto(x, y)
    dotter.dot(14, "orange")
    update()
    print("tap:", round(x, 1), round(y, 1))


def timer_dot():
    marker = Turtle(visible=False)
    marker.penup()
    marker.goto(0, 345)
    marker.dot(18, "#06d6a0")
    marker.color("#06d6a0")
    marker.write("timer ok", align="center", font=("Arial", 13, "normal"))
    update()
    print("timer callback ok")


def move_forward():
    pen.forward(25)


def turn_left():
    pen.left(20)


def turn_right():
    pen.right(20)


screen.onclick(tap_dot)
screen.ontimer(timer_dot, 1000)
screen.onkey(move_forward, "Up")
screen.onkey(turn_left, "Left")
screen.onkey(turn_right, "Right")
screen.listen()
done()
