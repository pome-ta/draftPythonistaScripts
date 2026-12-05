"""Comprehensive manual diagnostic for PythonIDE native turtle.

Run this inside the app after rebuilding.

What to check:
- The turtle page should not show a title in the top bar.
- The initial frame should appear fully drawn, without old cursors from prior runs.
- Only one visible turtle cursor should remain after the animated section.
- Tap anywhere to add orange dots.
- Hardware keyboard: Up moves the magenta turtle; Left/Right turn it.
- A green "timer ok" mark should appear near the top after about 1 second.
"""

import sys
import time
from turtle import *


print("turtle module:", sys.modules["turtle"].__file__)
print("_tkinter loaded:", "_tkinter" in sys.modules)

screen = Screen()
screen.title("This title should not appear in the top bar")
screen.setup(width=0.96, height=0.92)
screen.setworldcoordinates(-240, -430, 240, 430)
screen.bgcolor("#101820")
screen.tracer(0, 0)


def hidden(color_name="white", width=2):
    pen = Turtle(visible=False)
    pen.speed(0)
    pen.color(color_name)
    pen.pensize(width)
    return pen


def label(text, x, y, size=12, color_name="white"):
    pen = hidden(color_name, 1)
    pen.penup()
    pen.goto(x, y)
    pen.write(text, align="center", font=("Arial", size, "normal"))


def box(x, y, w, h, color_name="#355067"):
    pen = hidden(color_name, 1)
    pen.penup()
    pen.goto(x, y)
    pen.pendown()
    for d in (w, h, w, h):
        pen.forward(d)
        pen.left(90)


def star_at(x, y, size):
    pen = hidden("#ffd166", 3)
    pen.penup()
    pen.goto(x, y)
    pen.pendown()
    pen.fillcolor("#ef476f")
    pen.begin_fill()
    for _ in range(5):
        pen.forward(size)
        pen.right(144)
    pen.end_fill()


def arc_at(x, y):
    pen = hidden("#06d6a0", 5)
    pen.penup()
    pen.goto(x, y)
    pen.setheading(90)
    pen.pendown()
    pen.circle(65, 270, steps=36)


def undo_case():
    pen = hidden("#f8f9fa", 3)
    pen.penup()
    pen.goto(-190, -125)
    pen.pendown()
    pen.forward(70)
    pen.left(90)
    pen.forward(55)
    pen.undo()
    pen.stamp()


def clear_case():
    pen = Turtle(visible=False)
    pen.speed(0)
    pen.color("red")
    pen.penup()
    pen.goto(135, -120)
    pen.pendown()
    for _ in range(4):
        pen.forward(50)
        pen.left(90)
    pen.clear()


# Stable background layout.
frame = hidden("white", 2)
frame.penup()
frame.goto(-220, -395)
frame.pendown()
for distance in (440, 790, 440, 790):
    frame.forward(distance)
    frame.left(90)

axis = hidden("#5e768d", 1)
axis.penup()
axis.goto(-210, 0)
axis.pendown()
axis.goto(210, 0)
axis.penup()
axis.goto(0, -370)
axis.pendown()
axis.goto(0, 370)

for x, y, w, h in [
    (-210, 180, 185, 170),
    (25, 180, 185, 170),
    (-210, -25, 185, 170),
    (25, -25, 185, 170),
    (-210, -285, 420, 190),
]:
    box(x, y, w, h)

label("batch fill", -118, 325, 11, "#b8d8ff")
star_at(-170, 225, 95)

label("circle / arc", 118, 325, 11, "#b8d8ff")
arc_at(85, 230)

label("undo + stamp", -118, 120, 11, "#b8d8ff")
undo_case()
label("only horizontal line should remain", -118, -5, 10, "#d8e2dc")

label("clear()", 118, 120, 11, "#b8d8ff")
clear_case()
label("red square should be gone", 118, -5, 10, "#d8e2dc")

label("animation, click, timer, keyboard", 0, -125, 11, "#b8d8ff")
screen.update()

# Animated visible turtle section.
screen.tracer(1, 18)
driver = Turtle()
driver.color("magenta")
driver.pensize(3)
driver.penup()
driver.goto(-170, -240)
driver.pendown()

for step in range(5):
    driver.forward(62)
    driver.left(72)

time.sleep(0.15)
driver.penup()
driver.goto(0, -240)
driver.setheading(0)
driver.color("#4cc9f0")
driver.pendown()
for _ in range(4):
    driver.forward(35)
    driver.left(90)

driver.penup()
driver.goto(0, -330)
driver.color("magenta")
driver.setheading(0)
driver.pendown()
label("Tap for orange dots. Up/Left/Right move the visible turtle.", 0, -380, 12)


def tap_dot(x, y):
    dotter = Turtle(visible=False)
    dotter.penup()
    dotter.goto(x, y)
    dotter.dot(13, "orange")
    update()
    print("tap:", round(x, 1), round(y, 1))


def timer_ok():
    marker = Turtle(visible=False)
    marker.penup()
    marker.goto(0, 385)
    marker.dot(18, "#06d6a0")
    marker.color("#06d6a0")
    marker.write("timer ok", align="center", font=("Arial", 13, "normal"))
    update()
    print("timer callback ok")


def move_forward():
    driver.forward(25)


def turn_left():
    driver.left(20)


def turn_right():
    driver.right(20)


screen.onclick(tap_dot)
screen.ontimer(timer_ok, 1000)
screen.onkey(move_forward, "Up")
screen.onkey(turn_left, "Left")
screen.onkey(turn_right, "Right")
screen.listen()
done()
