"""Small native turtle smoke test.

Use this before the larger demo when checking rendering stability.
Expected: one magenta turtle cursor, all drawings inside the white border,
no flicker during the initial draw. Tap to add a small orange dot.
"""

import sys
from turtle import *


print("turtle module:", sys.modules["turtle"].__file__)
print("_tkinter loaded:", "_tkinter" in sys.modules)

screen = Screen()
screen.title("Native Turtle Smoke Test")
screen.setup(width=0.95, height=0.9)
screen.setworldcoordinates(-240, -430, 240, 430)
screen.tracer(0, 0)
screen.bgcolor("#102030")


def new_hidden():
    pen = Turtle(visible=False)
    pen.speed(0)
    return pen


border = new_hidden()
border.color("white")
border.pensize(2)
border.penup()
border.goto(-210, -380)
border.pendown()
for distance in (420, 760, 420, 760):
    border.forward(distance)
    border.left(90)

axes = new_hidden()
axes.color("#557080")
axes.penup()
axes.goto(-200, 0)
axes.pendown()
axes.goto(200, 0)
axes.penup()
axes.goto(0, -350)
axes.pendown()
axes.goto(0, 350)

fill = new_hidden()
fill.penup()
fill.goto(-125, 55)
fill.pendown()
fill.color("#ffd166", "#ef476f")
fill.begin_fill()
for _ in range(5):
    fill.forward(95)
    fill.right(144)
fill.end_fill()

arc = new_hidden()
arc.penup()
arc.goto(70, -120)
arc.pendown()
arc.color("#06d6a0")
arc.pensize(4)
arc.circle(70, 270, steps=36)

driver = Turtle()
driver.color("magenta")
driver.pensize(3)
driver.penup()
driver.goto(0, 0)
driver.pendown()


def tap(x, y):
    dotter = new_hidden()
    dotter.penup()
    dotter.goto(x, y)
    dotter.dot(12, "orange")
    update()
    print("tap:", round(x, 1), round(y, 1))


screen.onclick(tap)
screen.listen()
screen.update()
done()
