"""Generate abstract demonstration images on demand."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='New directory for the sample images')
    directory = parser.parse_args().directory
    directory.mkdir(parents=True, exist_ok=False)

    circle = Image.new('RGB', (1800, 1800), '#ece3cf')
    ImageDraw.Draw(circle).ellipse((300, 300, 1500, 1500), fill='#ae4936')
    circle.save(directory / '01.png')

    stripes = Image.new('RGB', (1500, 2000), '#ecd38b')
    draw = ImageDraw.Draw(stripes)
    for x in range(-2000, 1500, 320):
        draw.line((x, 0, x + 2000, 2000), fill='#244b57', width=120)
    stripes.save(directory / '02.png')


if __name__ == '__main__':
    main()
