import { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { Modal } from './ui.jsx'

// Newsio articles carry no pictures. This finds publisher pictures of the same story
// (POST /api/research/pictures) and lets the user pick one. Only the picture is borrowed:
// the text and the citation stay with the original article; the card credits the publisher.
export function withPicture(item, picture) {
  return { ...item, image_url: picture.image_url, image_source: picture.image_source || '', image_page: picture.image_page || null }
}

export function PicturePicker({ item, onPick, onClose }) {
  const [state, setState] = useState({ loading: true, results: [], error: null })

  useEffect(() => {
    const controller = new AbortController()
    api.pictures((item.title || '').slice(0, 120), controller.signal)
      .then(({ results }) => setState({ loading: false, results, error: results.length ? null : '找不到這則新聞的媒體圖片，可以改用 AI 底圖。' }))
      .catch((error) => { if (error.name !== 'AbortError') setState({ loading: false, results: [], error: error.message }) })
    return () => controller.abort()
  }, [item.title])

  return (
    <Modal title="選一張新聞圖片" desc={`「${item.title}」相關報導的分享圖，圖卡會標註圖片來源。`} onClose={onClose}>
      {state.loading ? <p className="meta">搜尋中…</p> : null}
      {state.error ? <p className="notice">{state.error}</p> : null}
      {state.results.length ? (
        <div className="picture-grid">
          {state.results.map((picture) => (
            <figure key={picture.image_url} className="picture-option">
              <img src={picture.image_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
              <figcaption className="meta">
                {picture.image_source || '未知來源'}
                {picture.image_page ? <> · <a href={picture.image_page} target="_blank" rel="noreferrer">原報導</a></> : null}
              </figcaption>
              <div className="row">
                <button className="btn primary" type="button" onClick={() => onPick(withPicture(item, picture), 'photo')}>用原圖</button>
                <button className="btn" type="button" onClick={() => onPick(withPicture(item, picture), 'blend')}>AI 融合</button>
              </div>
            </figure>
          ))}
        </div>
      ) : null}
      <p className="notice" style={{ marginTop: 12 }}>新聞照片多半有著作權。直接用原圖前請確認授權；不確定時選「AI 融合」或 AI 底圖。</p>
    </Modal>
  )
}
