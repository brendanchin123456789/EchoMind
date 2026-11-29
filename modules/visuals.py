"""Local, dependency-free artwork for EchoMind's interface."""
from math import cos, sin, pi
import base64
from html import escape


def reveal_text(text: str, *, animate: bool = True) -> str:
    """A short, accessible word reveal inspired by React Bits BlurText."""
    if not animate:
        return escape(text)
    words = ' '.join(f'<span style="--word:{n}">{escape(word)}</span>' for n, word in enumerate(text.split()))
    return f'<span class="text-reveal" aria-label="{escape(text, quote=True)}"><span aria-hidden="true">{words}</span></span>'


def assistant_orb() -> str:
    return '<div class="assistant-orb" aria-hidden="true"><i></i><i></i><div>' + sound_mark() + '</div></div>'


def aurora_background() -> str:
    """CSS light ribbons inspired by React Bits Soft Aurora, with no JS runtime."""
    return '<div class="aurora-field" aria-hidden="true"><i></i><i></i><i></i></div>'


def sound_mark() -> str:
    return '<span class="sound-mark" aria-hidden="true">' + ''.join(
        f'<i style="--bar:{height}px;--delay:{n * .12}s"></i>'
        for n, height in enumerate((12, 23, 32, 19, 10))
    ) + '</span>'


def signal_art() -> str:
    """Project a toroidal wire mesh; SVG stays sharp and works without scripts."""
    paths = []
    for ring in range(52):
        u = 2 * pi * ring / 52
        points = []
        for step in range(49):
            v = 2 * pi * step / 48
            x = (119 + 39 * cos(v)) * cos(u)
            y = (119 + 39 * cos(v)) * sin(u)
            z = 39 * sin(v)
            # Oblique projection gives depth without WebGL or external assets.
            yy = y * .56 - z * .83
            xx = x * .94 + yy * .12
            points.append(f'{260 + xx * 1.2:.2f},{172 + yy * 1.2:.2f}')
        paths.append(f'<path d="M{" L".join(points)}Z"/>')
    svg = ('<svg viewBox="0 0 520 344" fill="none" xmlns="http://www.w3.org/2000/svg">'
            '<defs><linearGradient id="signal-ink" x1="0" y1="0" x2="1" y2="1">'
            '<stop stop-color="#d3ecff"/><stop offset=".45" stop-color="#6da9ff"/>'
            '<stop offset="1" stop-color="#2954c5"/></linearGradient></defs>'
            '<g stroke="url(#signal-ink)" stroke-width=".8" opacity=".75">'
            + ''.join(paths) + '</g></svg>')
    # st.html sanitizes inline SVG paint-server references. An inert local data
    # image preserves the gradient without executing script or fetching assets.
    encoded = base64.b64encode(svg.encode()).decode()
    return ('<div class="signal-art" aria-hidden="true"><div class="signal-halo"></div>'
            f'<img class="signal-torus" src="data:image/svg+xml;base64,{encoded}" alt="">'
            '<div class="signal-core">' + sound_mark() + '</div>'
            '<span class="orbit-point orbit-point-a"></span><span class="orbit-point orbit-point-b"></span></div>')


def waveform() -> str:
    return '<div class="waveform" aria-hidden="true">' + ''.join(
        f'<i style="--wave:{12 + int(40 * abs(sin(i * .61) * cos(i * .19)))}px;--delay:{i * .04}s"></i>'
        for i in range(48)
    ) + '</div>'


def voice_visual() -> str:
    """Decorative voice ribbons, never a microphone/recording indicator."""
    layers = []
    for layer, color in enumerate(('#72a7ff', '#5dceec', '#a4daff', '#e0f5ff', '#9fbfff')):
        points = []
        for x in range(0, 601, 4):
            envelope = sin(pi * x / 600) ** 2
            y = 85 + sin(x / 44 + layer * .52) * envelope * (44 - layer * 4)
            points.append(f'{x},{y:.2f}')
        svg = ('<svg viewBox="0 0 600 170" preserveAspectRatio="none" fill="none" xmlns="http://www.w3.org/2000/svg">'
               f'<path d="M{" L".join(points)}" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/></svg>')
        encoded = base64.b64encode(svg.encode()).decode()
        layers.append(f'<img src="data:image/svg+xml;base64,{encoded}" alt="" style="--voice-delay:{layer * -.45}s">')
    return '<div class="voice-visual" aria-hidden="true">' + ''.join(layers) + '</div>'
