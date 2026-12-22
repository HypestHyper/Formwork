"""Original artwork for the feature demo: a logo, a leaf with a transparent background, and a paper form."""
import math
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))

logo = Image.new("RGBA", (600, 360), (0, 0, 0, 0))
d = ImageDraw.Draw(logo)
d.rounded_rectangle((20, 40, 300, 320), 60, fill=(35, 84, 74, 255))
for i, w in enumerate((180, 130, 160)):
    d.rounded_rectangle((70, 105 + i * 60, 70 + w, 135 + i * 60), 15, fill=(255, 190, 120, 255))
d.ellipse((330, 100, 560, 330), outline=(35, 84, 74, 255), width=38)
logo.save(os.path.join(HERE, "logo.png"))

leaf = Image.new("RGBA", (700, 900), (0, 0, 0, 0))
d = ImageDraw.Draw(leaf)
side = [(350 + 300 * math.sin(math.pi * t) ** 0.9 * (1 - 0.25 * t), 40 + 760 * t) for t in (i / 100 for i in range(101))]
other = [(700 - x, y) for x, y in reversed(side)]
d.polygon(side + other, fill=(56, 140, 90, 255))
d.line([(350, 90), (350, 880)], fill=(25, 80, 50, 255), width=16)
for k in range(6):
    y = 200 + k * 95
    for s in (-1, 1):
        d.line([(350, y + 60), (350 + s * (190 - k * 16), y - 20)], fill=(25, 80, 50, 255), width=9)
leaf.save(os.path.join(HERE, "leaf.png"))


def font(size, bold=False):
    return ImageFont.truetype("/usr/share/fonts/noto/NotoSans-%s.ttf" % ("Bold" if bold else "Regular"), size)


form = Image.new("L", (1654, 2339), 255)
d = ImageDraw.Draw(form)
d.text((827, 150), "ROOM BOOKING FORM", font=font(66, True), fill=0, anchor="mm")
d.text((140, 300), "Riverside Community Hall, 12 Mill Street", font=font(34), fill=0)
y = 430
for label in ("Name:", "Phone:", "Date:"):
    d.text((140, y), label, font=font(38), fill=0)
    d.line([(330, y + 48), (900, y + 48)], fill=0, width=3)
    y += 100
xs, ys = [140, 640, 940, 1220, 1514], [800, 890, 980, 1070, 1160, 1250]
for x in xs:
    d.line([(x, ys[0]), (x, ys[-1])], fill=0, width=4)
for yy in ys:
    d.line([(xs[0], yy), (xs[-1], yy)], fill=0, width=4)
rows = [["Room", "Hours", "Rate", "Amount"], ["Main hall", "3", "40", "120"], ["Kitchen", "2", "15", "30"],
        ["Meeting room", "1", "25", "25"], ["Total", "", "", "175"]]
for r, row in enumerate(rows):
    for c, text in enumerate(row):
        d.text((xs[c] + 20, ys[r] + 45), text, font=font(36, r == 0), fill=0, anchor="lm")
d.text((140, 1380), "Please leave the room as you found it. Keys go back to the front desk.", font=font(32), fill=0)
d.line([(900, 1650), (1500, 1650)], fill=0, width=3)
d.text((1200, 1690), "Signature", font=font(32), fill=0, anchor="mm")
form.save(os.path.join(HERE, "room-booking-form.png"))
print("ok")
