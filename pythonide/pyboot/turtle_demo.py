from turtle import *


def star(pen, size, color_name):
    pen.color(color_name)
    pen.begin_fill()
    for _ in range(5):
        pen.forward(size)
        pen.right(144)
    pen.end_fill()


screen = Screen()
screen.title("Native Turtle Demo")
screen.bgcolor("#101820")
screen.tracer(0)

artist = Turtle()
artist.speed(0)
artist.pensize(2)
artist.penup()
artist.goto(-160, 80)
artist.pendown()
artist.fillcolor("gold")
star(artist, 180, "gold")

spiral = Turtle()
spiral.speed(0)
spiral.color("cyan")
for i in range(90):
    spiral.forward(i * 2)
    spiral.right(91)

label = Turtle(visible=False)
label.penup()
label.goto(0, -210)
label.color("white")
label.write("Tap to draw a dot. Use arrow keys to move the small turtle.", align="center", font=("Arial", 16, "normal"))

driver = Turtle()
driver.color("magenta")
driver.penup()
driver.goto(0, 0)
driver.pendown()


def go_forward():
    driver.forward(20)
    update()


def turn_left():
    driver.left(20)
    update()


def turn_right():
    driver.right(20)
    update()


def tap(x, y):
    dotter = Turtle(visible=False)
    dotter.penup()
    dotter.goto(x, y)
    dotter.dot(18, "orange")
    update()


screen.onclick(tap)
screen.onkey(go_forward, "Up")
screen.onkey(turn_left, "Left")
screen.onkey(turn_right, "Right")
screen.listen()
screen.update()
done()
