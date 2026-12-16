import { useEffect, useRef, useState } from 'react'
import { drawEditorialCard, EDITORIAL_HEIGHT, EDITORIAL_WIDTH, loadEditorialFonts, loadImage } from '../lib/editorialCard.js'

// Preview of a BellD 編輯風 card: the same drawing code as the exported PNG, scaled to the column.
// The layout is fixed (like the account's posts), so nothing here is draggable.
export function EditorialCanvas({ card, compact = false }) {
  const ref = useRef(null)
  const [error, setError] = useState(null)
  const { background, logo } = card

  useEffect(() => {
    let alive = true
    Promise.all([
      loadEditorialFonts(),
      loadImage(background).catch(() => {
        if (alive) setError('底圖載入失敗，先顯示無底圖版本')
        return null
      }),
      loadImage(logo).catch(() => null),
    ]).then(([, bg, logoImg]) => {
      if (!alive || !ref.current) return
      if (bg || !background) setError(null)
      drawEditorialCard(ref.current.getContext('2d'), card, { background: bg, logo: logoImg })
    })
    return () => {
      alive = false
    }
  }, [card, background, logo])

  return (
    <article className={`artboard is-editorial${compact ? ' is-compact' : ''}`}>
      <canvas ref={ref} width={EDITORIAL_WIDTH} height={EDITORIAL_HEIGHT} aria-label={card.title || '圖卡預覽'} />
      <footer>
        <span>{error || 'BellD 編輯風 · 版面固定'}</span>
        <span>1080 × 1350</span>
      </footer>
    </article>
  )
}
