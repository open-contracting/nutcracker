from nutcracker.pdf import struck_text


class Page:
    """A page with the given strike lines and words, as a backend returns them."""

    size = (595, 842)

    def __init__(self, lines, words):
        self._lines = lines
        self._words = words

    def strike_lines(self):
        return self._lines

    def words(self):
        return self._words


def word(x0, y0, text, height=12, line=0):
    return (x0, y0, x0 + 8 * len(text), y0 + height, text, (0, line), False, 10)


def test_struck_text():
    page = Page([(100, 140, 106)], [word(60, 100, "keep"), word(100, 100, "gone"), word(140, 100, "kept")])

    assert struck_text(page) == "keep [skreślono: gone] kept\n"


def test_struck_text_tall_word():
    # A word box 5 lines tall, like grid references on a drawing joined into one word, is crossed by a line that
    # isn't a strike.
    words = [word(60, 100 + 14 * i, "text", line=i) for i in range(5)] + [word(300, 100, "BCDEF", height=70, line=5)]
    page = Page([(290, 360, 135)], words)

    assert struck_text(page) is None


def test_struck_text_large_heading():
    # A large heading's box is as tall as its font size, so a strike through it is marked.
    heading = (60, 100, 260, 143, "Zamówienie", (0, 0), False, 36)
    body = [word(60, 160 + 14 * i, "text", line=i + 1) for i in range(5)]
    page = Page([(60, 260, 122)], [heading, *body])

    assert struck_text(page) == "[skreślono: Zamówienie]\ntext\ntext\ntext\ntext\ntext\n"
