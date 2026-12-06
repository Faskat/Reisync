"""Audio-reactive, cell-bounded glitches for ANSI subtitle and character rows."""
import math
import random
import re


RESET = '\x1b[0m'
SGR = re.compile(r'(\x1b\[[0-9;]*m)')
# Horizontal travel, affected rows, noise density, chaotic bursts/sec, duration.
PROFILES = {
    'light': (0.025, 0.25, 0.015, 0.25, 0.14),
    'medium': (0.06, 0.50, 0.045, 0.55, 0.20),
    'heavy': (0.12, 0.80, 0.10, 0.9, 0.28),
}
NOISE = '░▒▓█/\\_<>#'
CONSOLE_NOISE = '░▒╱╲/\\#%<>[]_+=:01'
BLANK = (' ', '⠀')

# Shape-alike swaps: a glitched glyph keeps its silhouette but changes texture,
# so letters and art look "decayed" rather than covered with random noise.
_LOOKALIKE_GROUPS = (
    '█▓▉▇▆', '▓▒█', '▒░▓', '░▒⠿', '▀▔‾¯⎺', '▄▁▂_⎽', '▌▍▎▏│', '▐▕▎│',
    '▖▗▘▝▞▚', '■▪▮◼', '─━╌┄-', '│┃╎┆|', '┌╒╓┏', '┐╕╖┓', '└╘╙┗', '┘╛╜┛',
    'OoØ0Θ', 'AΛ4Д', 'EΣ3Ξ', 'IΙ1|l', 'SЅ5$', 'TТ7†', 'BЬ8ß', 'HН#', 'NИ',
    'RЯ', 'KК', 'XЖ×', 'CС(', 'PР', 'MМ', 'YУ¥', 'ЛΛ', 'ПΠ', 'ЗЭ3', 'ШЩ',
)
LOOKALIKE = {}
for _group in _LOOKALIKE_GROUPS:
    for _ch in _group:
        LOOKALIKE.setdefault(_ch, []).extend(c for c in _group if c != _ch)


def lookalike(ch, rng, erase=False):
    """A glyph of similar shape: braille loses or gains one or two dots, blocks and
    letters swap within their family. Unknown glyphs come back unchanged."""
    if '⠁' <= ch <= '⣿':
        bits = ord(ch) - 0x2800
        if erase:
            # только стираем точки: добавленные точки в контурном арте
            # сливаются в тёмную заливку
            on = [i for i in range(8) if bits >> i & 1]
            for i in rng.sample(on, min(len(on) - 1, rng.choice((1, 1, 2)))):
                bits &= ~(1 << i)
            return chr(0x2800 + bits)
        for _ in range(rng.choice((1, 1, 2))):
            bits ^= 1 << rng.randrange(8)
        return chr(0x2800 + (bits or (ord(ch) - 0x2800)))
    options = LOOKALIKE.get(ch) or LOOKALIKE.get(ch.upper())
    return rng.choice(options) if options else ch


def morph_patches(cells_rows, amount, rng, recolor, max_w=12, max_h=4, keep=0.25,
                  recolor_p=0.5, erase=False, count=(1.5, 4.5)):
    """Pick a few rectangles and swap every visible glyph inside for a lookalike.
    cells_rows is a list of cell lists, changed in place."""
    height = len(cells_rows)
    width = len(cells_rows[0]) if height else 0
    if amount <= 0.0 or width < 3:
        return
    for _ in range(round(amount * rng.uniform(*count))):
        pw = rng.randint(2, max(2, min(max_w, width // 3)))
        ph = rng.randint(1, max(1, min(max_h, height)))
        x0 = rng.randrange(max(1, width - pw))
        y0 = rng.randrange(max(1, height - ph + 1))
        color = recolor(rng) if rng.random() < recolor_p else None
        for y in range(y0, min(height, y0 + ph)):
            row = cells_rows[y]
            for x in range(x0, min(width, x0 + pw)):
                ch, style = row[x]
                if ch in BLANK or rng.random() < keep:
                    continue
                row[x] = (lookalike(ch, rng, erase), color or style)
COBALT, BLUE, CYAN, PINK = (f'\x1b[38;5;{index}m' for index in (27, 39, 51, 213))
BASS_COLORS = (COBALT, COBALT, BLUE, CYAN)
TREBLE_COLORS = (CYAN, CYAN, BLUE, COBALT)
MIXED_COLORS = (COBALT, BLUE, CYAN)


def _cells(row, width):
    """Separate colors from visible cells so slices never cut an ANSI escape."""
    cells = []
    style = ''
    for token in SGR.split(row):
        if token.startswith('\x1b['):
            # Input rows use foreground colors only; replace the previous color.
            style = '' if token in ('\x1b[0m', '\x1b[m') else token
        else:
            cells.extend((ch, style) for ch in token[:max(width - len(cells), 0)])
    return cells + [(' ', '')] * max(width - len(cells), 0)


def _row(cells):
    parts = []
    previous = None
    for ch, style in cells:
        if style != previous:
            parts.append(RESET + style)
            previous = style
        parts.append(ch)
    return ''.join(parts) + RESET


class CorruptedEffect:
    def __init__(self, strength='medium', rng=None):
        self.profile = PROFILES[strength]
        self.rng = rng if rng is not None else random.Random()
        self.last_time = None
        self.previous_bands = []
        self.previous_level = 0.0
        self.last_hit = -math.inf
        self.until = 0.0
        self.peak = 0.0
        self.amount = 0.0
        self.seed = 0
        self.on_beat = False
        self.colors = MIXED_COLORS

    def update(self, now, level, bands, playing):
        """Detect onsets and let occasional interference fill gaps between hits."""
        dt = 0.0 if self.last_time is None else max(0.0, min(now - self.last_time, 0.25))
        self.last_time = now
        values = [max(0.0, min(float(v), 1.0)) for v in bands]
        level = max(0.0, min(float(level), 1.0))
        rises = []
        flux = 0.0
        if len(values) == len(self.previous_bands) and values:
            rises = [max(v - old, 0.0) for v, old in zip(values, self.previous_bands)]
            # Both bass kicks and bright snare/hi-hat transients can tear the frame.
            flux = max(sum(rises) / len(rises), max(rises) * 0.45)
        rise = max(level - self.previous_level, flux)
        self.previous_bands = values
        self.previous_level = level
        if not playing:
            self.amount = 0.0
            self.until = now
            self.on_beat = False
            return

        _, _, _, chaos_rate, duration = self.profile
        hit = rise > 0.08 and now - self.last_hit >= 0.09
        chaos = (not hit and now >= self.until and level >= 0.06
                 and self.rng.random() < 1 - math.exp(-chaos_rate * dt))
        if hit or chaos:
            self.peak = min(1.0, 0.55 + rise * 2.5) if hit else self.rng.uniform(0.35, 0.85)
            self.until = now + duration * self.rng.uniform(0.65, 1.2)
            self.seed = self.rng.randrange(1 << 30)
            self.on_beat = hit
            self.colors = MIXED_COLORS
            if hit:
                self.last_hit = now
                bass = max(rises[:max(1, len(rises) // 5)], default=0.0)
                treble = max(rises[len(rises) * 2 // 3:], default=0.0)
                if bass > max(0.12, 1.2 * treble):
                    self.colors = BASS_COLORS
                elif treble > max(0.12, 1.2 * bass):
                    self.colors = TREBLE_COLORS
        remaining = max(self.until - now, 0.0)
        self.amount = self.peak * min(remaining / 0.08, 1.0)

    def _accent(self, rng):
        return PINK if self.on_beat and rng.random() < 0.08 else rng.choice(self.colors)

    def apply(self, rows, width, now, salt=0):
        if self.amount <= 0.0 or width <= 0 or not rows:
            return rows
        travel, density, noise, _, _ = self.profile
        # Repeat a slice for a few frames, then jump: deliberate breakcore stutter.
        rng = random.Random(self.seed + int(now * 14) * 31 + salt)
        source = [_cells(row, width) for row in rows]
        result = []
        max_shift = max(1, round(width * travel * self.amount))
        band_size = rng.randint(1, 3)
        shift = 0
        vertical = 0
        affected = False
        for y, cells in enumerate(source):
            if y % band_size == 0:
                affected = rng.random() < density * self.amount
                shift = rng.choice((-1, 1)) * rng.randint(1, max_shift)
                vertical = rng.choice((-1, 0, 0, 0, 1)) if affected else 0
            if not affected:
                result.append(rows[y])
                continue
            cells = list(source[max(0, min(y + vertical, len(source) - 1))])
            if shift > 0:
                cells = [(' ', '')] * shift + cells[:width - shift]
            else:
                cells = cells[-shift:] + [(' ', '')] * (-shift)
            if rng.random() < self.amount * 0.4 and width >= 6:
                start = rng.randrange(width - 3)
                fragment = cells[start:start + 3]
                end = min(width, start + rng.randint(2, 4) * 3)
                cells[start:end] = (fragment * 4)[:end - start]
            for x, (ch, _) in enumerate(cells):
                if ch in BLANK:
                    original, _ = source[y][x]
                    if original not in BLANK and rng.random() < self.amount * 0.5:
                        cells[x] = (original, self.colors[0])
                elif rng.random() < noise * self.amount:
                    glyph = chr(rng.randint(0x2801, 0x28ff)) if '⠀' <= ch <= '⣿' else rng.choice(NOISE)
                    cells[x] = (glyph, self._accent(rng))
            result.append(cells)
        morph = [list(source[y]) if isinstance(r, str) else r for y, r in enumerate(result)]
        touched = [not isinstance(r, str) for r in result]
        before = [list(r) for r in morph]
        # арт держит форму: редкие куски не больше 3x3, половина клеток куска
        # не трогается, брайль только теряет точки, перекраска редкая
        morph_patches(morph, self.amount, rng, self._accent, max_w=3, max_h=3, keep=0.5,
                      recolor_p=0.15, erase=True, count=(0.5, 2.0))
        return [_row(m) if touched[y] or m != before[y] else rows[y]
                for y, m in enumerate(morph)]

    def lyric_margins(self, rows, full_rows, width, now):
        """Add a short burst beside the full lyric silhouette, including during reveal."""
        if not self.on_beat or self.amount < 0.35:
            return rows

        candidates = []
        for y, full_row in enumerate(full_rows):
            line = full_row[:width]
            if not line.strip():
                continue
            left = len(line) - len(line.lstrip())
            right = len(line.rstrip())
            margins = [(max(0, left - 12), left - 2),
                       (right + 2, min(width, right + 12))]
            margins = [(start, end) for start, end in margins if end > start]
            if margins:
                candidates.append((y, margins))
        if not candidates:
            return rows

        rng = random.Random(self.seed + int(now * 14) * 31 + 2027)
        count = max(1, round(len(candidates) * self.amount * 0.3))
        result = list(rows)
        for y, margins in rng.sample(candidates, count):
            cells = _cells(rows[y], width)
            start, end = rng.choice(margins)
            length = min(end - start, rng.randint(2, 5))
            x = rng.randint(start, end - length)
            color = self._accent(rng)
            cells[x:x + length] = [(rng.choice(CONSOLE_NOISE), color) for _ in range(length)]
            result[y] = _row(cells)
        return result

    def lyric_decay(self, rows, width, now):
        """Turn pieces of the lyric letters into lookalike glyphs; text width is kept."""
        if self.amount <= 0.0 or not rows or width <= 0:
            return rows
        rng = random.Random(self.seed + int(now * 14) * 31 + 4049)
        cells = [_cells(row, width) for row in rows]
        before = [list(c) for c in cells]
        morph_patches(cells, self.amount * 0.7, rng, self._accent)
        if cells == before:
            return rows
        return [_row(c) if c != b else row for c, b, row in zip(cells, before, rows)]
