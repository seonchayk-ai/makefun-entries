import os
import sys
from operator import ne

CHAR = [bytes((c,)) for c in range(97, 123)]
CNT = [str(i).encode() for i in range(1000)]


def encode(data):
    n = len(data)
    if n == 0:
        return b""
    if n > 20000:
        sample = data[:8192]
        boundaries = sum(map(ne, sample, sample[1:]))
        mean_run = 8192 / (boundaries + 1)
        if mean_run >= 4:
            from itertools import groupby

            return b"".join(
                CHAR[c - 97] + (CNT[k] if k < 1000 else str(k).encode())
                for c, g in groupby(data)
                for k in (len(list(g)),)
            )
        import re

        buf = bytearray(2 * n)
        buf[0::2] = data
        buf[1::2] = b"1" * n
        return re.sub(
            rb"([a-z])1(?:\1[1])+",
            lambda m: m.group(1)
            + (
                CNT[k]
                if (k := (m.end() - m.start()) // 2) < 1000
                else str(k).encode()
            ),
            buf,
        )
    out = []
    append = out.append
    i = 0
    while i < n:
        c = data[i]
        j = i + 1
        while j < n and data[j] == c:
            j += 1
        k = j - i
        append(CHAR[c - 97] + (CNT[k] if k < 1000 else str(k).encode()))
        i = j
    return b"".join(out)


def main():
    try:
        names = [name for name in os.listdir("/input") if name.endswith(".in")]
    except OSError:
        names = []
    if names:
        name = names[0]
        with open("/input/" + name, "rb") as f:
            data = f.read().strip()
        result = encode(data)
        os.makedirs("/output", exist_ok=True)
        with open("/output/" + name[:-3] + ".out", "wb") as f:
            f.write(result + b"\n")
    else:
        data = sys.stdin.buffer.read().strip()
        sys.stdout.buffer.write(encode(data) + b"\n")


if __name__ == "__main__":
    main()
