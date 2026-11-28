// A post caption as it will read on the platform, except for the citation block the backend
// appends (services/generation.py source_block):
//   —
//   📰 引用來源｜Newsio
//   <article title>
//   🔗 newsio.io/zh-TW/n/…
// Platforms only take plain text, so the post itself carries the bare link. In the app we show
// the title as a hyperlink instead and hide the raw URL line.
const LINK_MARK = '🔗 '
const SOURCE_MARK = '📰 '

// showUrl: the review page shows the raw link too, so every word that will be posted (and scanned
// for sensitive words, QA BUG-11) is visible there.
export function CaptionText({ text, showUrl = false }) {
  const lines = (text || '').split('\n')
  const start = lines.findIndex((line, i) => line.startsWith(SOURCE_MARK) && lines[i - 1] === '—')
  if (start < 0) return text
  const end = lines.findIndex((line, i) => i > start && !line.trim())
  const block = lines.slice(start, end < 0 ? lines.length : end)
  const linkLine = block.find((line) => line.startsWith(LINK_MARK))
  const href = linkLine ? `https://${linkLine.slice(LINK_MARK.length).trim()}` : null
  const safe = href && /^https:\/\/[a-z0-9.-]+\.[a-z]{2,}(\/\S*)?$/i.test(href) ? href : null
  const [head, title] = block
  const before = lines.slice(0, start - 1).join('\n').trimEnd()
  const after = end < 0 ? '' : lines.slice(end).join('\n')
  const hasTitle = Boolean(title && !title.startsWith(LINK_MARK))
  const label = hasTitle ? title : '查看新聞'
  return (
    <>
      {before}
      <span className="caption-source">
        {head}
        {hasTitle || safe ? '\n' : null}
        {safe ? <a href={safe} target="_blank" rel="noreferrer">{label}</a> : hasTitle ? title : null}
        {showUrl && linkLine ? <>{'\n'}<small className="caption-url">{linkLine}</small></> : null}
      </span>
      {after}
    </>
  )
}
