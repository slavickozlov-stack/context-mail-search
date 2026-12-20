const cyan = "#75edff"
const bands = ["#258ffc", cyan, "#d4ffff"]

// Keep the same pattern between searches. Only resize repaints the points.
function paint(canvas, ctx) {
  const w = canvas.clientWidth, h = canvas.clientHeight
  if (!w || !h) return
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  canvas.width = Math.round(w * dpr)
  canvas.height = Math.round(h * dpr)
  const compact = w <= 680
  const cx = w * (compact ? .79 : .816)
  const heading = document.getElementById("heading")
  const cy = compact ? heading.offsetTop + heading.offsetHeight / 2 : h * .54
  const scale = compact ? Math.min(.83, w / 550) : Math.min(h / 260, w / 880)
  canvas.style.transformOrigin = cx + "px " + cy + "px"
  ctx.setTransform(scale * dpr, 0, 0, scale * dpr, cx * dpr, cy * dpr)

  let seed = 3911
  function random() {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
    return seed / 4294967296
  }
  function dot(x, y, radius, alpha, color = cyan) {
    ctx.fillStyle = color
    ctx.globalAlpha = alpha
    ctx.beginPath()
    ctx.arc(x, y, radius, 0, Math.PI * 2)
    ctx.fill()
  }
  function glow(x, radius, alpha, color = cyan) {
    const light = ctx.createRadialGradient(x, 0, 0, x, 0, radius)
    light.addColorStop(0, color)
    light.addColorStop(1, color + "00")
    dot(x, 0, radius, alpha, light)
  }

  glow(-38, 280, .54, "#086fda")
  // Each band narrows to zero at the same point, then fans out to the right.
  const stretch = Math.max(1, w / (1050 * scale))
  for (const [layer, color] of bands.entries()) {
    for (let row = -12; row <= 12; row++) {
      const thread = row % 6 === 0 ? new Path2D() : null
      for (let col = -126; col <= 55; col++) {
        const x = col * 4.3
        const spread = Math.min(1, Math.abs(x) / 169)
        const wave = 82 * Math.sin(x / 169 * 1.72 + (layer - 1) * .49)
        const width = 32 + 24 * Math.cos(x * .011 + layer)
        const y = spread * (wave + row / 12 * width + (layer - 1) * 27)
        thread?.lineTo(x * stretch, y)
        if (random() < .79) {
          const fade = Math.max(0, Math.min(1, (x + 515) / 365))
          dot(x * stretch, y, .49 + random() * .78, fade * (.2 + .67 * random()), color)
        }
      }
      if (thread) {
        ctx.strokeStyle = color
        ctx.lineWidth = .56
        ctx.globalAlpha = .21
        ctx.stroke(thread)
      }
    }
  }
  for (let i = 0; i < 650; i++) {
    const x = random() * 695 - 475
    const y = (Math.sin(x / 94) * 76 + (random() - .5) * 210) * Math.min(Math.abs(x) / 140, 1)
    dot(x * stretch, y, random() * 1.7, .1 + random() * .6)
  }

  ctx.globalAlpha = .5
  ctx.fillStyle = cyan
  ctx.fillRect(-125, -.35, 250, .7)
  glow(0, 74, .44)
  glow(0, 29, .92)
  glow(0, 16, .88, "#f0ffff")
  ctx.strokeStyle = cyan
  ctx.lineWidth = .8
  for (const [radius, opacity] of [[22, .88], [38, .37]]) {
    ctx.globalAlpha = opacity
    ctx.beginPath()
    ctx.arc(0, 0, radius, 0, Math.PI * 2)
    ctx.stroke()
  }
  dot(0, 0, 6.6, 1, "#fff")
}

export function drawStream(canvas) {
  const ctx = canvas.getContext("2d")
  if (!ctx) return () => {}
  const reduced = matchMedia("(prefers-reduced-motion: reduce)")
  new ResizeObserver(() => paint(canvas, ctx)).observe(canvas)
  let animation
  return () => {
    animation?.cancel()
    if (reduced.matches) return
    animation = canvas.animate([
      {transform:"scale(1.21)", opacity:.25},
      {transform:"scale(1)", opacity:1},
    ], {duration:850, easing:"cubic-bezier(.15,.7,.24,1)"})
  }
}
