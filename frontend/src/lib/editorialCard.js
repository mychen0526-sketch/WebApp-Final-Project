// BellD 編輯風: the card look of the @belld.ai Instagram account, drawn on a 1080×1350 (4:5) canvas.
// The editor preview (EditorialCanvas) and the exported PNG that gets published both call
// drawEditorialCard, so what the user sees is exactly what goes out.
//
//   ┌──────────────────────────────┐
//   │ KICKER (orange, caps)        │  ← subtitle field
//   │                              │
//   │ Headline in white bold,      │  ← title field (size follows the font slider)
//   │ left aligned                 │
//   │ ━━━ (orange bar)             │
//   │ One or two plain sentences.  │  ← description field
//   │                              │
//   │ CTA (orange, caps)           │
//   │ Photo: … / Pixabay           │  ← credit, only for a stock / news photo
//   │ ──────────────────────────── │
//   │ BellD             @belld.ai  │  ← brand logo (template named "logo") or name; account handle
//   └──────────────────────────────┘
//
// With a picture behind it the card is dark (photo desaturated and darkened, like the account's
// Pixabay covers); without one it is the account's cream text card with dark type.

export const EDITORIAL_WIDTH = 1080
export const EDITORIAL_HEIGHT = 1350
export const ACCENT = '#F26B21'
const FONT = "Manrope, 'Noto Sans TC', sans-serif"
const PAD = 76
const TEXT_WIDTH = EDITORIAL_WIDTH - PAD * 2

const DARK = { ink: '#FFFFFF', body: '#D9D9D9', soft: 'rgba(255,255,255,0.62)', rule: 'rgba(255,255,255,0.28)', kicker: ACCENT, cta: ACCENT }
const LIGHT = { ink: '#151515', body: '#3B3B3B', soft: 'rgba(21,21,21,0.55)', rule: 'rgba(21,21,21,0.2)', kicker: '#151515', cta: '#151515', paper: '#F1EFEA' }

/** The CTA line under the text. Published cards are single images, so it points to the caption. */
export function editorialCta(language) {
  if (language === 'zh') return '完整重點在貼文內文'
  if (language === 'both') return '完整重點在貼文內文 · FULL BREAKDOWN IN THE CAPTION'
  return 'FULL BREAKDOWN IN THE CAPTION'
}

const imageCache = new Map()
export function loadImage(url) {
  if (!url) return Promise.resolve(null)
  if (!imageCache.has(url)) {
    imageCache.set(url, new Promise((resolve, reject) => {
      const img = new Image()
      img.crossOrigin = 'anonymous'
      img.onload = () => resolve(img)
      img.onerror = () => {
        imageCache.delete(url)
        reject(new Error('圖片載入失敗'))
      }
      img.src = url
    }))
  }
  return imageCache.get(url)
}

export async function loadEditorialFonts() {
  if (!document.fonts?.load) return
  await Promise.all(['500 36px Manrope', '700 76px Manrope', '800 40px Manrope'].map((f) => document.fonts.load(f).catch(() => null)))
}

// Latin words stay whole, CJK breaks between characters; explicit newlines are kept.
const TOKENS = /[⺀-鿿豈-﫿＀-￯　-〿]|[^\s⺀-鿿豈-﫿＀-￯　-〿]+|\s+/g
export function wrapWords(ctx, text, maxWidth) {
  const lines = []
  for (const paragraph of String(text || '').split('\n')) {
    let line = ''
    for (const token of paragraph.match(TOKENS) || []) {
      const next = line + token
      if (ctx.measureText(next).width > maxWidth && line.trim()) {
        lines.push(line.trimEnd())
        line = token.trimStart()
      } else {
        line = next
      }
    }
    lines.push(line.trimEnd())
  }
  return lines.filter((item, index) => item || index === 0)
}

function cover(ctx, img, w, h) {
  const ratio = Math.max(w / img.width, h / img.height)
  const dw = img.width * ratio
  const dh = img.height * ratio
  ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh)
}

function spaced(ctx, text, x, y, tracking) {
  // canvas letterSpacing is not everywhere yet: draw character by character
  if ('letterSpacing' in ctx) {
    ctx.letterSpacing = `${tracking}px`
    ctx.fillText(text, x, y)
    ctx.letterSpacing = '0px'
    return
  }
  let cursor = x
  for (const char of text) {
    ctx.fillText(char, cursor, y)
    cursor += ctx.measureText(char).width + tracking
  }
}

function lines(ctx, list, x, y, lead) {
  for (const line of list) {
    ctx.fillText(line, x, y)
    y += lead
  }
  return y
}

/**
 * @param {CanvasRenderingContext2D} ctx a 1080×1350 canvas
 * @param {object} card { kicker, title, description, cta, credit, brand, handle, font }
 * @param {{background?: HTMLImageElement|null, logo?: HTMLImageElement|null}} images
 */
export function drawEditorialCard(ctx, card, { background = null, logo = null } = {}) {
  const W = EDITORIAL_WIDTH
  const H = EDITORIAL_HEIGHT
  const theme = background ? DARK : LIGHT
  ctx.save()
  ctx.clearRect(0, 0, W, H)
  ctx.textBaseline = 'top'
  ctx.textAlign = 'left'

  // ---- background
  if (background) {
    ctx.fillStyle = '#111'
    ctx.fillRect(0, 0, W, H)
    ctx.filter = 'saturate(0.45) brightness(0.72) contrast(1.06)'
    cover(ctx, background, W, H)
    ctx.filter = 'none'
    const shade = ctx.createLinearGradient(0, 0, 0, H)
    shade.addColorStop(0, 'rgba(12,12,12,0.55)')
    shade.addColorStop(0.42, 'rgba(12,12,12,0.38)')
    shade.addColorStop(0.7, 'rgba(12,12,12,0.55)')
    shade.addColorStop(1, 'rgba(12,12,12,0.9)')
    ctx.fillStyle = shade
    ctx.fillRect(0, 0, W, H)
    const side = ctx.createLinearGradient(0, 0, W, 0)
    side.addColorStop(0, 'rgba(12,12,12,0.35)')
    side.addColorStop(0.75, 'rgba(12,12,12,0)')
    ctx.fillStyle = side
    ctx.fillRect(0, 0, W, H)
  } else {
    ctx.fillStyle = theme.paper
    ctx.fillRect(0, 0, W, H)
  }

  // ---- kicker
  const kicker = String(card.kicker || '').trim()
  if (kicker) {
    ctx.font = `700 24px ${FONT}`
    ctx.fillStyle = theme.kicker
    spaced(ctx, kicker.toUpperCase(), PAD, 96, 1.2)
  }

  // ---- headline, orange bar, description (one block from y = 330 down)
  const titleSize = Math.round(Math.min(96, Math.max(56, (card.font || 30) * 2.5)))
  ctx.font = `700 ${titleSize}px ${FONT}`
  const titleLines = wrapWords(ctx, card.title || '', TEXT_WIDTH)
  ctx.fillStyle = theme.ink
  let y = lines(ctx, titleLines, PAD, 330, Math.round(titleSize * 1.14))
  y += 18
  ctx.fillStyle = ACCENT
  ctx.fillRect(PAD, y, 104, 9)
  y += 9 + 34
  if (card.description) {
    ctx.font = `500 36px ${FONT}`
    ctx.fillStyle = theme.body
    lines(ctx, wrapWords(ctx, card.description, TEXT_WIDTH).slice(0, 5), PAD, y, 52)
  }

  // ---- bottom: CTA, credit, rule, logo + handle
  const ruleY = 1214
  if (card.cta) {
    ctx.font = `800 23px ${FONT}`
    ctx.fillStyle = theme.cta
    spaced(ctx, String(card.cta).toUpperCase(), PAD, card.credit ? 1110 : 1150, 0.8)
  }
  if (card.credit) {
    ctx.font = `500 19px ${FONT}`
    ctx.fillStyle = theme.soft
    ctx.fillText(card.credit, PAD, 1158)
  }
  ctx.fillStyle = theme.rule
  ctx.fillRect(PAD, ruleY, TEXT_WIDTH, 2)

  const footY = 1280
  if (logo) {
    const h = 56
    const w = Math.min(320, (logo.width / logo.height) * h)
    ctx.drawImage(logo, PAD, footY - h / 2, w, h)
  } else if (card.brand) {
    ctx.font = `800 44px ${FONT}`
    ctx.fillStyle = theme.ink
    ctx.textBaseline = 'middle'
    ctx.fillText(card.brand, PAD, footY)
    // the brand's orange mark after the name
    const end = PAD + ctx.measureText(card.brand).width
    ctx.fillStyle = ACCENT
    ctx.beginPath()
    ctx.arc(end + 14, footY - 14, 8, 0, Math.PI * 2)
    ctx.fill()
    ctx.textBaseline = 'top'
  }
  if (card.handle) {
    ctx.font = `500 22px ${FONT}`
    ctx.fillStyle = theme.ink
    ctx.textAlign = 'right'
    ctx.textBaseline = 'middle'
    ctx.fillText(card.handle, W - PAD, footY)
  }
  ctx.restore()
}

/** Draw the card off-screen and return the PNG to publish. */
export async function exportEditorialCard(card) {
  await loadEditorialFonts()
  const [background, logo] = await Promise.all([loadImage(card.background), loadImage(card.logo).catch(() => null)])
  const canvas = document.createElement('canvas')
  canvas.width = EDITORIAL_WIDTH
  canvas.height = EDITORIAL_HEIGHT
  drawEditorialCard(canvas.getContext('2d'), card, { background, logo })
  return new Promise((resolve, reject) => {
    try {
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('匯出圖卡失敗'))), 'image/png')
    } catch (error) {
      reject(error)
    }
  })
}
