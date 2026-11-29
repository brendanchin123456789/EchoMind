import React, { useEffect, useRef } from "react";

// Choose the less crowded of two random positions. The field stays irregular
// without leaving large gaps or bunching several bright dots together.
function nearestDistance(x, y, dots, width, height) {
  let nearest = Infinity;
  for (const dot of dots) {
    const dx = Math.abs(x - dot.x);
    const dy = Math.abs(y - dot.y);
    nearest = Math.min(nearest,
      (Math.min(dx, 1 - dx) * width) ** 2 + (Math.min(dy, 1 - dy) * height) ** 2);
  }
  return nearest;
}

function makeDot(dots, width, height) {
  let x = Math.random(), y = Math.random();
  const otherX = Math.random(), otherY = Math.random();
  if (nearestDistance(otherX, otherY, dots, width, height) > nearestDistance(x, y, dots, width, height)) {
    x = otherX;
    y = otherY;
  }
  const angle = Math.random() * Math.PI * 2;
  const speed = 2 + Math.random() * 4;
  return {
    x, y,
    vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
    radius: 1.2 + Math.random() * 1.4,
    intensity: Math.random(),
  };
}

export default function AmbientDotsBackground({ dark }) {
  const canvas = useRef(null);
  const dots = useRef([]);
  useEffect(() => {
    const element = canvas.current;
    const ctx = element.getContext("2d");
    if (!ctx) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let width, height, frame, previous;

    function draw(now) {
      // Even the fastest dot travels less than a quarter pixel in 1/30 s.
      if (previous !== undefined && now - previous < 1000 / 30 - 1) {
        frame = requestAnimationFrame(draw);
        return;
      }
      const dt = previous === undefined ? 0 : Math.min((now - previous) / 1000, 0.1);
      previous = now;
      ctx.clearRect(0, 0, width, height);
      const spanX = width + 16, spanY = height + 16;
      for (const dot of dots.current) {
        // Wrap outside the visible area so even the glow clears the edge.
        dot.x = (dot.x + dot.vx * dt / spanX + 1) % 1;
        dot.y = (dot.y + dot.vy * dt / spanY + 1) % 1;
        const large = dot.radius > 2.2;
        ctx.fillStyle = dark ? (large ? "#ffffff" : "#d4d4d8") : (large ? "#27272a" : "#3f3f46");
        ctx.globalAlpha = dark ? 0.25 + dot.intensity * 0.5 : 0.22 + dot.intensity * 0.33;
        ctx.shadowBlur = dark && large ? 2 : 0;
        ctx.shadowColor = "#ffffff";
        ctx.beginPath();
        ctx.arc(dot.x * spanX - 8, dot.y * spanY - 8, dot.radius, 0, Math.PI * 2);
        ctx.fill();
      }
      if (!document.hidden && !reduced.matches) frame = requestAnimationFrame(draw);
    }

    function sync() {
      cancelAnimationFrame(frame);
      previous = undefined;
      if (document.hidden) return;
      width = element.clientWidth;
      height = element.clientHeight;
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      element.width = Math.round(width * ratio);
      element.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const count = Math.min(91, Math.max(17, Math.round(width * height / 15000)));
      dots.current.length = Math.min(count, dots.current.length);
      while (dots.current.length < count) dots.current.push(makeDot(dots.current, width, height));
      draw(performance.now());
    }
    sync();
    window.addEventListener("resize", sync);
    document.addEventListener("visibilitychange", sync);
    reduced.addEventListener("change", sync);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", sync);
      document.removeEventListener("visibilitychange", sync);
      reduced.removeEventListener("change", sync);
    };
  }, [dark]);
  return <canvas ref={canvas} className="ambient-dots" aria-hidden="true" />;
}
