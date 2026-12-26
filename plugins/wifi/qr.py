"""A small QR code maker: bytes only, medium error correction, up to 331 bytes.
After ISO/IEC 18004."""

# version: (error correction bytes in a block, sizes of the data blocks)
BLOCKS = {1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2), 6: (16, [27] * 4),
          7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2), 9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44]),
          11: (30, [50] + [51] * 4), 12: (22, [36] * 6 + [37] * 2), 13: (22, [37] * 8 + [38])}
MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
         lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: r * c % 2 + r * c % 3 == 0,
         lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]

EXP, LOG = [1] * 512, [0] * 256
for _i in range(1, 512):
    EXP[_i] = EXP[_i - 1] * 2 ^ (0x11D if EXP[_i - 1] > 127 else 0)
for _i in range(255):
    LOG[EXP[_i]] = _i


def make(data):
    """Rows of booleans, True is black. Leave 4 modules of white around it."""
    version = next((v for v, (_, blocks) in BLOCKS.items() if len(data) <= sum(blocks) - (2 if v < 10 else 3)), None)
    if version is None:
        raise ValueError("Too much for a QR code")
    bits = _bits(data, version)
    best = None
    for number, mask in enumerate(MASKS):
        grid, free = _frame(version, number)
        for (r, c), bit in zip(free, bits):
            grid[r][c] = bool(bit) != mask(r, c)
        score = _penalty(grid)
        if best is None or score < best[0]:
            best = score, grid
    return best[1]


def _bits(data, version):
    correction, sizes = BLOCKS[version]
    room = sum(sizes)
    bits = "0100" + format(len(data), "08b" if version < 10 else "016b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += ([0xEC, 0x11] * room)[:room - len(words)]
    blocks, start = [], 0
    for size in sizes:
        blocks.append(words[start:start + size])
        start += size
    checks = [_correction(block, correction) for block in blocks]
    # The blocks take turns, byte by byte.
    mixed = [block[i] for i in range(max(sizes)) for block in blocks if i < len(block)]
    mixed += [check[i] for i in range(correction) for check in checks]
    return [byte >> shift & 1 for byte in mixed for shift in range(7, -1, -1)] + [0] * 7       # spare modules are 0


def _correction(block, count):
    """Reed-Solomon: the rest after dividing by (x - 1)(x - 2)(x - 4)..."""
    divisor = [1]
    for i in range(count):
        divisor = [a ^ (EXP[LOG[b] + i] if b else 0) for a, b in zip(divisor + [0], [0] + divisor)]
    rest = block + [0] * count
    for i in range(len(block)):
        if rest[i]:
            for j, value in enumerate(divisor):
                rest[i + j] ^= EXP[LOG[rest[i]] + LOG[value]] if j else 0
    return rest[len(block):]


def _frame(version, mask):
    """(grid with everything but the data, places for the data in their order)"""
    size = 17 + 4 * version
    grid = [[None] * size for _ in range(size)]
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):            # the three big corners
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < size and 0 <= left + c < size:
                    ring = max(abs(r - 3), abs(c - 3))
                    grid[top + r][left + c] = ring not in (2, 4)
    if version > 1:
        last = size - 7
        places = [6, last] if version < 7 else [6, (6 + last) // 2, last]
        for r in places:
            for c in places:
                if grid[r][c] is None:
                    for y in range(-2, 3):
                        for x in range(-2, 3):
                            grid[r + y][c + x] = max(abs(y), abs(x)) != 1
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = i % 2 == 0
    grid[size - 8][8] = True

    about = _checked(mask, 10, 0x537) ^ 0x5412      # medium correction is 00
    for i in range(15):
        bit = bool(about >> i & 1)
        grid[i if i < 6 else i + 1 if i < 8 else size - 15 + i][8] = bit
        grid[8][size - 1 - i if i < 8 else 7 if i == 8 else 14 - i] = bit
    if version >= 7:
        about = _checked(version, 12, 0x1F25)
        for i in range(18):
            grid[i // 3][size - 11 + i % 3] = grid[size - 11 + i % 3][i // 3] = bool(about >> i & 1)

    free, up = [], True
    for right in [c for c in range(size - 1, 0, -2) if c > 6] + [5, 3, 1]:
        for r in (range(size - 1, -1, -1) if up else range(size)):
            free += [(r, c) for c in (right, right - 1) if grid[r][c] is None]
        up = not up
    return grid, free


def _checked(value, extra, divisor):
    rest = value << extra
    while rest.bit_length() > extra:
        rest ^= divisor << rest.bit_length() - extra - 1
    return value << extra | rest


def _penalty(grid):
    """How hard it is to read; the mask with the lowest number wins."""
    size, score = len(grid), 0
    for lines in (grid, list(zip(*grid))):
        for line in lines:
            row = "".join("1" if cell else "0" for cell in line)
            run = 1
            for a, b in zip(row, row[1:] + "x"):
                if a == b:
                    run += 1
                    continue
                score += run - 2 if run >= 5 else 0
                run = 1
            score += 40 * sum(row.startswith(("10111010000", "00001011101"), i) for i in range(size - 10))
    for r in range(size - 1):
        for c in range(size - 1):
            score += 3 * (grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1])
    black = sum(map(sum, grid)) * 100 / size ** 2
    return score + 10 * int(abs(black - 50) / 5)
