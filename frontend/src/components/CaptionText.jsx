// A post caption as it will read on the platform. The backend ends it with a block
// (services/generation.py source_block):
//   —
//   Newsio 評級這份報導為第 4 級影響力等級（共 6 級）   ← only when Newsio rated the story
//   詳情可見 newsio.io/zh-TW/n/…
// Platforms only take plain text, so the post carries the bare address. In the app the address
// is shown as a link; the text stays exactly what will be posted (QA BUG-11).
const DETAIL_HEADS = ['詳情可見 Details: ', '詳情可見 ', 'Details: ']
const IMPACT_HEADS = ['Newsio 評級', 'Newsio rates']
const isBlockLine = (line) => [...DETAIL_HEADS, ...IMPACT_HEADS].some((head) => line.startsWith(head))

function DetailLine({ line }) {
  const head = DETAIL_HEADS.find((h) => line.startsWith(h))
  if (!head) return line
  const address = line.slice(head.length).trim()
  const href = `https://${address}`
  const safe = /^https:\/\/[a-z0-9.-]+\.[a-z]{2,}(\/\S*)?$/i.test(href)
  return (
    <>
      {head}
      {safe ? <a href={href} target="_blank" rel="noreferrer">{address}</a> : address}
    </>
  )
}

// showUrl is kept for callers; the address is always visible now.
// eslint-disable-next-line no-unused-vars
export function CaptionText({ text, showUrl = false }) {
  const lines = (text || '').split('\n')
  const start = lines.findIndex((line, i) => i > 0 && lines[i - 1] === '—' && isBlockLine(line))
  if (start < 0) return text
  const end = lines.findIndex((line, i) => i > start && !line.trim())
  const block = lines.slice(start, end < 0 ? lines.length : end)
  const before = lines.slice(0, start - 1).join('\n').trimEnd()
  const after = end < 0 ? '' : lines.slice(end).join('\n')
  return (
    <>
      {before}
      <span className="caption-source">
        {block.map((line, i) => (
          <span key={i}>
            {i ? '\n' : null}
            <DetailLine line={line} />
          </span>
        ))}
      </span>
      {after}
    </>
  )
}
