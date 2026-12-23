"""Schéma : deux PCM1802 sur Raspberry Pi 5 (seconde entrée AudioPiTx), même style que branchement-pcm1802.svg.
Usage : python tools/schemas/branchement_pi5_2_pcm1802.py docs/img/branchement-pi5-2-pcm1802.svg"""
import sys

W, H = 1160, 1050
SANS = "'Segoe UI',Helvetica,Arial,sans-serif"
MONO = "Consolas,'DejaVu Sans Mono',monospace"
out = []


def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, t, size=13, weight=400, fill="#e2e8f0", anchor=None, family=SANS):
    a = f' text-anchor="{anchor}"' if anchor else ""
    out.append(f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}"{a} fill="{fill}">{esc(t)}</text>')


# ------------------------------------------------------------------ connecteur
X0, Y0, DY = 350, 148, 30            # broches impaires à x=350, paires à x=392
def pin_xy(n):
    row = (n - 1) // 2
    return (X0 if n % 2 else X0 + 42), Y0 + row * DY

NAMES = {1: "3V3", 2: "5V", 3: "GPIO2 · SDA", 4: "5V", 5: "GPIO3 · SCL", 6: "GND", 7: "GPIO4 · GPCLK0", 8: "GPIO14 · TXD",
         9: "GND", 10: "GPIO15 · RXD", 11: "GPIO17", 12: "GPIO18 · I2S BCK", 13: "GPIO27", 14: "GND", 15: "GPIO22 · I2S DIN 1",
         16: "GPIO23", 17: "3V3", 18: "GPIO24", 19: "GPIO10 · MOSI", 20: "GND", 21: "GPIO9 · MISO", 22: "GPIO25",
         23: "GPIO11 · SCLK", 24: "GPIO8 · CE0", 25: "GND", 26: "GPIO7 · CE1", 27: "GPIO0 · ID_SD", 28: "GPIO1 · ID_SC",
         29: "GPIO5", 30: "GND", 31: "GPIO6", 32: "GPIO12", 33: "GPIO13", 34: "GND", 35: "GPIO19 · I2S LRCK",
         36: "GPIO16", 37: "GPIO26", 38: "GPIO20 · I2S DIN 0", 39: "GND", 40: "GPIO21"}
RED, GREY, TEAL, PINK, VIOLET, BLUE, ORANGE, LIME = ("#f87171", "#cbd5e1", "#2dd4bf", "#f472b6", "#a78bfa", "#60a5fa",
                                                     "#fbbf24", "#a3e635")
USED = {2: RED, 4: RED, 6: GREY, 12: TEAL, 34: GREY, 38: PINK, 15: LIME, 35: VIOLET, 17: ORANGE, 39: GREY}


def kind(n):
    nm = NAMES[n]
    return "5v" if nm == "5V" else "3v3" if nm == "3V3" else "gnd" if nm == "GND" else "gpio"


def header():
    out.append(f'<rect x="328" y="128" width="86" height="610" rx="8" fill="#111827" stroke="#334155"/>')
    for n in range(1, 41):
        x, y = pin_xy(n)
        k = kind(n)
        base = {"5v": ("#7f1d1d", "#ef4444", "#fca5a5"), "3v3": ("#78350f", "#f59e0b", "#fcd34d"),
                "gnd": ("#1f2937", "#6b7280", "#94a3b8"), "gpio": ("#14532d", "#22c55e", "#64748b")}[k]
        if n in USED:
            c = USED[n]
            shape = (f'<circle cx="{x}" cy="{y}" r="9" fill="{c}" stroke="{c}" stroke-width="2.5"/>')
            num_fill, lab_fill, lab_w = "#0b1120", "#f8fafc", 700
        else:
            shape = (f'<rect x="{x - 9}" y="{y - 9}" width="18" height="18" rx="3" fill="{base[0]}" stroke="{base[1]}" stroke-width="1.5"/>'
                     if n == 1 else f'<circle cx="{x}" cy="{y}" r="9" fill="{base[0]}" stroke="{base[1]}" stroke-width="1.5"/>')
            num_fill, lab_fill, lab_w = "#e2e8f0", base[2], 400
        out.append(shape)
        text(x - 0.5, y + 4, str(n), 10, 700, num_fill, "middle", MONO)
        if n % 2:
            text(x - 66, y + 5, NAMES[n], 13, lab_w, lab_fill, "end")
        else:
            text(x + 32, y + 5 - (10 if n in USED else 0), NAMES[n], 13, lab_w, lab_fill)


# ------------------------------------------------------------------ fils (sauts aux croisements)
wires = []      # (couleur, [(x, y), …])


def wire(color, pts, dot_end=True):
    wires.append((color, pts, dot_end))


def segments(pts):
    return list(zip(pts, pts[1:]))


def draw_wires():
    horiz = []   # (y, x1, x2, indice du fil)
    for i, (c, pts, _) in enumerate(wires):
        for (a, b) in segments(pts):
            if a[1] == b[1]:
                horiz.append((a[1], min(a[0], b[0]), max(a[0], b[0]), i))
    R = 6
    for i, (c, pts, dot_end) in enumerate(wires):
        d = f"M{pts[0][0]},{pts[0][1]}"
        for (a, b) in segments(pts):
            if a[0] == b[0]:          # vertical : saut au-dessus des fils horizontaux des autres
                x, y1, y2 = a[0], a[1], b[1]
                step = 1 if y2 > y1 else -1
                cross = sorted((y for (y, h1, h2, j) in horiz
                                if j != i and h1 < x < h2 and min(y1, y2) + R < y < max(y1, y2) - R), key=lambda y: y * step)
                for y in cross:
                    d += f" L{x},{y - step * R} A{R},{R} 0 0 {1 if step > 0 else 0} {x},{y + step * R}"
                d += f" L{b[0]},{b[1]}"
            else:
                d += f" L{b[0]},{b[1]}"
        out.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>')
        if dot_end:
            out.append(f'<circle cx="{pts[-1][0]}" cy="{pts[-1][1]}" r="6" fill="{c}"/>')


def junction(x, y, c):
    out.append(f'<circle cx="{x}" cy="{y}" r="5.5" fill="{c}" stroke="#0b1120" stroke-width="1.5"/>')


# ------------------------------------------------------------------ cartes
BX1, BX2 = 740, 1060                 # bords gauche et droit des deux cartes
T_Y, T_H = 112, 330                  # carte du haut : seconde carte (esclave), données sur GPIO22
B_Y, B_H = 500, 330                  # carte du bas : première carte (maître), données sur GPIO20


def board(y, h, title, sub, color):
    out.append(f'<rect x="{BX1}" y="{y}" width="{BX2 - BX1}" height="{h}" rx="12" fill="#0f172a" stroke="#475569" stroke-width="1.5"/>')
    cx = (BX1 + BX2) / 2
    text(cx + 10, y + 70, title, 19, 700, "#e2e8f0", "middle")
    text(cx + 10, y + 94, "PCM1802", 19, 700, color, "middle")
    text(cx + 10, y + 116, sub, 12.5, 400, "#94a3b8", "middle")


def pin_label(x, y, t, c, anchor=None):
    text(x, y, t, 14, 700, c, anchor)


def settings(y, rows, notes):
    """Réglages par fils (pointillés depuis 3.3V) ; rows : [(nom, explication, à 1 ?)]."""
    x0 = BX1 + 62
    text(x0, y, "Réglages sur la carte", 13, 700, "#e2e8f0")
    text(x0, y + 24, "3.3V", 13, 700, "#fcd34d")
    text(x0 + 34, y + 24, "broche de la carte (régulateur)", 12, 400, "#94a3b8")
    ys = []
    for k, (name, expl, high) in enumerate(rows):
        yy = y + 34 + 24 * k
        if high:
            ys.append(yy)
            out.append(f'<line x1="{x0 + 18}" y1="{yy}" x2="{x0 + 48}" y2="{yy}" stroke="#f59e0b" stroke-width="2.5" stroke-dasharray="6 4"/>')
            out.append(f'<rect x="{x0 + 48}" y="{yy - 6}" width="12" height="12" rx="2" fill="#78350f" stroke="#f59e0b" stroke-width="1.5"/>')
        else:
            out.append(f'<rect x="{x0 + 48}" y="{yy - 6}" width="12" height="12" rx="2" fill="#1f2937" stroke="#6b7280" stroke-width="1.5"/>')
        text(x0 + 68, yy + 5, name, 13, 700, "#f8fafc")
        text(x0 + 118, yy + 5, expl, 12.5, 400, "#94a3b8")
    if ys:
        out.append(f'<line x1="{x0 + 18}" y1="{y + 32}" x2="{x0 + 18}" y2="{max(ys)}" stroke="#f59e0b" stroke-width="2.5" stroke-dasharray="6 4"/>')
    for k, t in enumerate(notes):
        text(x0, y + 34 + 24 * len(rows) + 4 + 19 * k, t, 12.5, 400, "#94a3b8")


def main(path):
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
               f'aria-label="Branchement de deux cartes ADC PCM1802 sur le connecteur GPIO du Raspberry Pi 5, avec un oscillateur commun">')
    out.append(f'<rect width="{W}" height="{H}" rx="18" fill="#0b1120"/>')
    text(40, 42, "Deux cartes PCM1802 sur Raspberry Pi 5 · seconde entrée (expérimental)", 22, 700)
    text(40, 66, "Connecteur GPIO 40 broches vu de dessus : broche 1 côté carte microSD, ports USB / Ethernet vers le bas. "
                 "Overlay i2s-adc-dual.", 14, 400, "#94a3b8")
    header()

    board(T_Y, T_H, "Seconde carte", "esclave · I2S · horloges reçues", LIME)
    board(B_Y, B_H, "Première carte", "maître 256 fs · I2S", BLUE)

    # carte du haut (esclave) : +5V, GND, BCK à gauche ; DOUT et LRCK sur le bord haut ; SCK à droite
    t5, tg, tb = pin_xy(2)[1], pin_xy(6)[1], pin_xy(12)[1]
    wire(RED, [(402, t5), (BX1, t5)]); pin_label(BX1 + 14, t5 + 5, "+5V", RED)
    wire(GREY, [(402, tg), (BX1, tg)]); pin_label(BX1 + 14, tg + 5, "GND", GREY)
    wire(TEAL, [(402, tb), (BX1, tb)]); pin_label(BX1 + 14, tb + 5, "BCK", TEAL)
    # DOUT de la seconde carte -> GPIO22 (broche 15), par le dessus du connecteur
    x15, y15 = pin_xy(15)
    wire(LIME, [(x15 - 10, y15), (318, y15), (318, 98), (820, 98), (820, T_Y)])
    pin_label(820, T_Y + 24, "DOUT", LIME, "middle")
    text(560, 91, "données de la seconde carte → GPIO22", 12, 400, "#bef264", "middle")
    # LRCK : GPIO19 (broche 35) -> première carte (en bas) et seconde (bord haut)
    x35, y35 = pin_xy(35)
    wire(VIOLET, [(x35 - 10, y35), (308, y35), (308, 82), (950, 82), (950, T_Y)])
    pin_label(950, T_Y + 24, "LRCK", VIOLET, "middle")
    junction(308, y35, VIOLET)

    # carte du bas (maître) : +5V (broche 4), BCK (branche), GND (34), DOUT (38), LRCK (dessous)
    b5, bb, bg, bd, bl = 544, 586, pin_xy(34)[1], pin_xy(38)[1], 800
    y4 = pin_xy(4)[1]
    wire(RED, [(402, y4), (530, y4), (530, b5), (BX1, b5)]); pin_label(BX1 + 14, b5 + 5, "+5V", RED)
    wire(TEAL, [(470, tb), (470, bb), (BX1, bb)]); pin_label(BX1 + 14, bb + 5, "BCK", TEAL)
    junction(470, tb, TEAL)
    wire(GREY, [(402, bg), (BX1, bg)]); pin_label(BX1 + 14, bg + 5, "GND", GREY)
    wire(PINK, [(402, bd), (BX1, bd)]); pin_label(BX1 + 14, bd + 5, "DOUT", PINK)
    wire(VIOLET, [(308, y35), (308, bl), (BX1, bl)]); pin_label(BX1 + 14, bl + 5, "LRCK", VIOLET)
    text(600, bd + 22, "données de la première carte → GPIO20", 12, 400, "#f9a8d4", "middle")

    # oscillateur commun : 3V3 (broche 17), GND (broche 39), sortie -> SCK des deux cartes
    OX, OY, OW, OH = 420, 856, 230, 88
    out.append(f'<rect x="{OX}" y="{OY}" width="{OW}" height="{OH}" rx="10" fill="#0f172a" stroke="{BLUE}" stroke-width="1.5"/>')
    text(OX + OW / 2 + 12, OY + 30, "Oscillateur 24,576 MHz", 15, 700, "#e2e8f0", "middle")
    text(OX + OW / 2 + 12, OY + 51, "3,3 V, sortie CMOS", 12.5, 400, "#94a3b8", "middle")
    text(OX + OW / 2 + 12, OY + 70, "(12,288 MHz pour 48 kHz)", 12.5, 400, "#94a3b8", "middle")
    x17, y17 = pin_xy(17)
    x39, y39 = pin_xy(39)
    wire(ORANGE, [(x17 - 10, y17), (292, y17), (292, OY + 66), (OX, OY + 66)])
    text(OX - 8, OY + 61, "VCC", 12, 700, ORANGE, "end")
    wire(GREY, [(x39 - 10, y39), (300, y39), (300, OY + 26), (OX, OY + 26)])
    text(OX - 8, OY + 21, "GND", 12, 700, GREY, "end")
    sy_t, sy_b = T_Y + 250, B_Y + 250
    wire(BLUE, [(OX + OW, OY + 44), (1105, OY + 44), (1105, sy_t), (BX2, sy_t)])
    wire(BLUE, [(1105, sy_b), (BX2, sy_b)])
    junction(1105, sy_b, BLUE)
    pin_label(BX2 - 12, sy_t + 5, "SCK", BLUE, "end")
    pin_label(BX2 - 12, sy_b + 5, "SCK", BLUE, "end")
    text(880, OY + 36, "33 Ω en série (conseillé)", 12, 400, "#93c5fd", "middle")
    text(880, OY + 62, "horloge système SCKI, la même pour les deux cartes", 12, 400, "#93c5fd", "middle")

    draw_wires()

    settings(T_Y + 150, [("PDW", "sinon en veille", True), ("MD0", "libre (0) : esclave", False),
                          ("MD1", "libre (0) : esclave", False), ("FMT0", "format I2S", True)], [])
    settings(B_Y + 150, [("PDW", "sinon en veille", True), ("MD0", "maître", True),
                          ("MD1", "256 fs", True), ("FMT0", "format I2S", True)], [])
    for y in (T_Y, B_Y):
        text(BX1 + 62, y + 278, "OSR : à 0 · FMT1, BYPAS : libres (0)", 12.5, 400, "#94a3b8")
        text(BX1 + 62, y + 298, "FSY : non connecté", 12.5, 400, "#94a3b8")
        text((BX1 + BX2) / 2, y + 322, "entrée ligne G / D", 12.5, 400, "#64748b", "middle")

    # légende
    ly = 1020
    for x, c, t in ((40, "#ef4444", "5 V"), (99, "#f59e0b", "3,3 V"), (176, "#6b7280", "masse"), (253, "#22c55e", "GPIO libre")):
        out.append(f'<circle cx="{x}" cy="{ly - 5}" r="7" fill="#111827" stroke="{c}" stroke-width="2"/>')
        text(x + 14, ly, t, 13, 400, "#cbd5e1")
    text(40, ly - 40, "Point : contact · saut : fils qui se croisent sans contact · pointillés : fils à ajouter sur la carte.", 13, 400, "#94a3b8")
    text(40, ly - 20, "Seconde carte en esclave : elle reçoit BCK et LRCK de la première. Fils courts (moins de 10 cm). "
                      "Signaux en 3,3 V : jamais de 5 V sur un GPIO.", 13, 400, "#94a3b8")
    text(385, ly, "OSR à 0 obligatoire à 88,2 et 96 kHz · 48 kHz avec 24,576 MHz : MD1 à 0 (maître 512 fs).", 13, 400, "#94a3b8")
    out.append("</svg>")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")


main(sys.argv[1])
