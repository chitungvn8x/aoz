"""Writes styles/light.css: the light twin of every hard-coded dark colour in app.css and the web page.

Run after changing a colour in app.css:  python aoz_desktop/web/make_light_css.py
(tests/desktop/test_wall_ui.py fails when the file is out of date.)
Colours set through the variables of :root are given by hand below.
"""
import colorsys
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT_LIGHT = """:root[data-theme=light] {
  color-scheme: light;
  --bg-app: #e8efef; --bg-sidebar: #ffffff; --bg-surface-1: #ffffff; --bg-surface-2: #f1f6f6; --bg-surface-3: #e3ecec;
  --bg-hover: #dbe7e7; --border-subtle: #d0dcdc;
  --text-main: #10203a; --text-secondary: #40536e; --text-muted: #5a6c82; --text-inverse: #ffffff;
  --color-success: #05734f; --color-success-bg: #d8f3e8; --color-warning: #8d4d09; --color-warning-bg: #fdedce;
  --color-danger: #bd2738; --color-danger-bg: #fde4e7; --color-info: #0a6480; --color-info-bg: #dbf1f7;
}
"""
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)")
PAINT = re.compile(r"^(background(-color|-image)?|border(-\w+)?(-color)?|outline(-color)?|scrollbar-color|fill|stroke)$")
NOT_PAINT = ("border-radius", "border-collapse", "border-spacing", "border-width", "border-style")
ALWAYS_DARK = ("dv-", "device-viewer", "viewer-", "toast")      # pictures of a screen keep a dark frame


def parse(text):
    if text.startswith("#"):
        h = text[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + ((int(h[6:8], 16) / 255) if len(h) == 8 else 1.0,)
    parts = [float(x) for x in re.findall(r"[\d.]+", text)]
    return parts[0] / 255, parts[1] / 255, parts[2] / 255, (parts[3] if len(parts) > 3 else 1.0)


def write(h, l, s, a):
    r, g, b = (round(x * 255) for x in colorsys.hls_to_rgb(h, l, s))
    return f"#{r:02x}{g:02x}{b:02x}" if a >= 1 else f"rgba({r}, {g}, {b}, {a:g})"


def light(text, paint, solid):
    """paint: a surface or a line; otherwise a letter colour. solid: the letters stand on a strong colour."""
    r, g, b, a = parse(text)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    bluish = 0.52 < h < 0.68
    if not paint:
        if solid or l < 0.5 and s < 0.5:
            return text
        if s < 0.35 or (bluish and l > 0.72) or l > 0.93:
            return write(0.6, 0.15 if l > 0.88 else 0.26 if l > 0.76 else 0.36, 0.33, a)
        return write(h, 0.30, max(0.6, min(s, 0.85)), a)
    if l > 0.9:                                                      # white veil on dark
        return write(0.58, 0.2, 0.4, a) if a < 1 else text
    if s > 0.5 and l > 0.3 or l > 0.42:                              # button colours, bright lines
        return text
    if a < 1 and l < 0.06:                                            # shade: behind a dialog, or of a panel
        return text if a >= 0.5 else write(0.52, 0.2, 0.4, round(a * 0.3, 3))
    if bluish or s < 0.3:
        level = 0.93 if l < 0.08 else 1.0 if l < 0.145 else 0.965 if l < 0.19 else 0.92 if l < 0.26 else 0.83
        return write(0.5, level, 0.22, a)
    return write(h, 0.92 if l < 0.24 else 0.8, 0.6, a)


def strong(value):
    for m in COLOUR.finditer(value):
        r, g, b, a = parse(m.group())
        _, l, s = colorsys.rgb_to_hls(r, g, b)
        if a > 0.7 and s > 0.5 and 0.25 < l < 0.62:
            return True
    return "var(--accent" in value and "subtle" not in value or "var(--color-danger)" in value


def rules(css, media=""):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i = 0
    while (j := css.find("{", i)) >= 0:
        head, depth, k = css[i:j].strip(), 1, j + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body, i = css[j + 1:k - 1], k
        if head.startswith("@media"):
            yield from rules(body, head)
        elif not head.startswith("@"):
            yield media, head, body


def inline():
    """The same for colours written straight into style="..." by the page and its scripts."""
    texts = [HERE / "index.html", *sorted((HERE / "scripts").glob("*.js"))]
    source = "\n".join(p.read_text(encoding="utf-8") for p in texts if p.name != "wall_ui.js")
    for old in sorted({c.lower() for c in COLOUR.findall(source) if len(c) == 7 and c.startswith("#") and c.lower() != "#ffffff"}):
        new = light(old, False, False)
        if new != old:
            yield f':root[data-theme=light] :is([style*="color: {old}"], [style*="color:{old}"]) {{ color: {new} !important; }}\n'
    veils = {(m[1], m[2]) for m in re.finditer(r"(background|background-color|border|border-top|border-bottom): ?(?:1px solid )?(rgba\([^)]*\))", source)}
    for key, old in sorted(veils):
        r, g, b, a = parse(old)
        new = light(old, True, False)
        if new == old or a >= 0.5 and key.startswith("background") and max(r, g, b) < 0.06:
            continue
        lead = "1px solid " if key.startswith("border") else ""
        spaced = "rgba(" + ", ".join(re.findall(r"[\d.]+", old)) + ")"
        names = ", ".join(f'[style*="{key}: {lead}{text}"]' for text in sorted({old, spaced}))
        target = "border-color" if lead else "background-color"
        yield f":root[data-theme=light] :is({names}) {{ {target}: {new} !important; }}\n"


def build():
    css = (HERE / "styles" / "app.css").read_text(encoding="utf-8")
    css += "\n".join(re.findall(r"<style>(.*?)</style>", (HERE / "index.html").read_text(encoding="utf-8"), re.S))
    out = ["/* Made by make_light_css.py from app.css. Do not edit by hand. */\n", ROOT_LIGHT]
    for media, head, body in rules(css):
        if ":root" in head or any(word in head for word in ALWAYS_DARK):
            continue
        lines = [d.split(":", 1) for d in body.split(";") if ":" in d]
        solid = any(k.strip().startswith("background") and strong(v) for k, v in lines)
        new = []
        for key, value in lines:
            key, value = key.strip(), " ".join(value.split())
            paint = bool(PAINT.match(key)) and key not in NOT_PAINT
            if paint or key == "color":              # also the unchanged ones: the order of the rules must hold
                new.append(f"{key}: {COLOUR.sub(lambda m: light(m.group(), paint, solid), value)}")
        if new:
            scoped = ", ".join(":where(:root[data-theme=light]) " + part.strip() for part in head.split(","))
            rule = f"{scoped} {{ {'; '.join(new)}; }}\n"
            out.append(f"{media} {{ {rule.strip()} }}\n" if media else rule)
    return "".join(out + list(inline()))


if __name__ == "__main__":
    (HERE / "styles" / "light.css").write_text(build(), encoding="utf-8", newline="\n")
