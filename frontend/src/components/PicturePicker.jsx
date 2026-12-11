import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { Modal } from './ui.jsx'

const QUERY_MAX = 200

// Newsio articles carry no pictures. This searches free stock photos by keyword (Pixabay by
// default, POST /api/research/pictures) and lets the user pick one. Only the picture is used: the
// text and the citation stay with the article; the card credits "<photographer> · <source>".
// The server says which source answered (`credit`); its link must be shown with the results.
export function withPicture(item, picture, sourceName = '圖庫') {
  return { ...item, image_url: picture.image_url, image_source: picture.image_source || sourceName, image_page: picture.image_page || null }
}

function messageOf(error) {
  // an old backend without the route answers FastAPI's plain 404
  return /not found/i.test(error.message || '') ? '後端還沒有圖片搜尋功能，請重新啟動後端後再試。' : error.message
}

export function PicturePicker({ item, keyword, onPick, onClose }) {
  const [query, setQuery] = useState((keyword || item.title || '').slice(0, QUERY_MAX))
  const [state, setState] = useState({ loading: false, results: [], error: null, searched: '', credit: null })

  const run = useCallback((text, signal) => {
    const clean = text.trim()
    if (!clean) return
    setState((current) => ({ ...current, loading: true, error: null }))
    api.pictures(clean, signal)
      .then(({ results, credit }) => setState({ loading: false, results, credit: credit || null, searched: clean, error: results.length ? null : '找不到這個關鍵字的圖片，換個詞試試（英文關鍵字通常結果較多）。' }))
      .catch((error) => { if (error.name !== 'AbortError') setState((current) => ({ ...current, loading: false, results: [], searched: clean, error: messageOf(error) })) })
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    run(query, controller.signal)
    return () => controller.abort()
    // search once with the starting keyword; later searches come from the form
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <Modal title="找圖片" desc="用關鍵字搜尋免費圖庫的照片，圖卡會標註攝影師與圖庫名稱。" onClose={onClose}>
      <form className="row search-row" onSubmit={(event) => { event.preventDefault(); run(query) }}>
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value.slice(0, QUERY_MAX))}
          maxLength={QUERY_MAX}
          placeholder="例如：半導體、AI 晶片、semiconductor"
          aria-label="圖片關鍵字"
        />
        <button className="btn primary" type="submit" disabled={state.loading}>{state.loading ? '搜尋中…' : '搜尋'}</button>
      </form>
      {state.error ? <p className="notice" style={{ marginTop: 10 }}>{state.error}</p> : null}
      {state.results.length ? (
        <div className="picture-grid" style={{ marginTop: 12 }}>
          {state.results.map((picture) => (
            <figure key={picture.image_url} className="picture-option">
              <img src={picture.thumb_url || picture.image_url} alt={picture.alt || ''} loading="lazy" referrerPolicy="no-referrer" />
              <figcaption className="meta">
                {picture.image_page
                  ? <a href={picture.image_page} target="_blank" rel="noreferrer">{picture.photographer || '攝影師'}</a>
                  : (picture.photographer || '攝影師')}
                {state.credit ? ` · ${state.credit.name}` : ''}
              </figcaption>
              <div className="row">
                <button className="btn primary" type="button" onClick={() => onPick(withPicture(item, picture, state.credit?.name), 'photo')}>用這張</button>
                <button className="btn" type="button" onClick={() => onPick(withPicture(item, picture, state.credit?.name), 'blend')}>AI 融合</button>
              </div>
            </figure>
          ))}
        </div>
      ) : null}
      {state.credit ? (
        <p className="meta" style={{ marginTop: 12 }}>
          圖片來源：<a href={state.credit.url} target="_blank" rel="noreferrer">{state.credit.name}</a>
          {state.searched ? ` · 「${state.searched}」` : ''}
        </p>
      ) : null}
    </Modal>
  )
}
