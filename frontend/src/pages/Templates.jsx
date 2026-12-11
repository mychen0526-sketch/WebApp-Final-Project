import { useRef, useState } from 'react'
import { useStudio } from '../context.js'
import { EDITORIAL_STYLE, LANGUAGES, logoTemplate, STYLES, TONES } from '../studio.js'

export function TemplatesPage() {
  const { state, patch, applyTemplate, addTemplate, removeTemplate, pickTemplate, saveBrand, saveDefaultTone, saveDefaultLanguage } = useStudio()
  const [name, setName] = useState('')
  const fileRef = useRef(null)

  function upload(event) {
    const file = event.target.files?.[0]
    addTemplate(file, name)
    setName('')
    event.target.value = ''
  }

  return (
    <div className="stack">
      <article className="card">
        <h3>品牌設定</h3>
        <p className="sub">名稱會出現在圖卡角落；預設語氣、語言和下面套用的版型都會存到後端，下次登入沿用。</p>
        <div className="row">
          <label className="field" style={{ flex: 1 }}>
            品牌名稱
            <input value={state.company} onChange={(event) => patch({ company: event.target.value })} onBlur={saveBrand} />
          </label>
          <label className="field" style={{ width: 220 }}>
            預設語氣
            <select value={state.tone} onChange={(event) => saveDefaultTone(event.target.value)}>
              {[...new Set([state.tone, ...TONES])].map((item) => <option key={item}>{item}</option>)}
            </select>
          </label>
          <label className="field" style={{ width: 180 }}>
            預設語言
            <select value={state.language} onChange={(event) => saveDefaultLanguage(event.target.value)}>
              {LANGUAGES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
        </div>
      </article>

      <article className="card">
        <h3>我的圖片模板</h3>
        <p className="sub">上傳自己做好的底圖（PNG 或 JPEG，8 MB 內，建議 1080×1080）。套用後圖卡用這張當背景，AI 只寫文字、不再產底圖。</p>
        <div className="row">
          <label className="field" style={{ flex: 1 }}>
            模板名稱（可不填）
            <input value={name} placeholder="例如：週報封面" onChange={(event) => setName(event.target.value)} />
          </label>
          <input ref={fileRef} type="file" accept="image/png,image/jpeg" hidden onChange={upload} />
          <button className="btn primary" type="button" onClick={() => fileRef.current?.click()}>上傳圖片模板</button>
        </div>
        {state.templates.length ? (
          <div className="grid-4" style={{ marginTop: 14 }}>
            {state.templates.map((item) => (
              <div key={item.id} className="stack" style={{ gap: 8 }}>
                <div className="template-thumb" style={{ backgroundImage: `url("${item.url}")`, boxShadow: item.id === state.templateId ? '0 0 0 2px var(--accent)' : 'none' }} />
                <b style={{ fontSize: 13.5 }}>{item.name}</b>
                <div className="row">
                  <button className="btn soft" type="button" onClick={() => pickTemplate(item.id)}>
                    {item.id === state.templateId ? '使用中' : '套用到工作台'}
                  </button>
                  <button className="btn" type="button" onClick={() => removeTemplate(item.id)}>移除</button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="meta" style={{ marginTop: 12 }}>還沒有模板。沒上傳時，圖卡用下面四種配色。</p>
        )}
      </article>

      <div className="grid-4">
        {STYLES.map((item, index) => {
          const editorial = index === EDITORIAL_STYLE
          return (
            <article className="surface" key={item[2]} style={state.style === index ? { boxShadow: '0 0 0 2px var(--accent)' } : undefined}>
              {editorial ? (
                <div className="editorial-swatch" aria-hidden="true">
                  <span className="k">AGENT CREDENTIALS</span>
                  <b>Login expired. Now what?</b>
                  <i />
                </div>
              ) : (
                <div style={{ height: 120, borderRadius: 10, background: `linear-gradient(145deg, ${item[0]}, ${item[1]})` }} />
              )}
              <h3 style={{ marginTop: 12 }}>{item[2]}</h3>
              <p className="sub">
                {editorial
                  ? `@belld.ai 的 IG 版型：4:5 直式、壓暗的真實照片、橘色小標與底線。${logoTemplate(state) ? '底部用你上傳的 logo。' : '上傳名稱含「logo」的透明 PNG，底部就會換成 logo。'}`
                  : '套用為圖卡底色'}
              </p>
              <button className="btn soft" onClick={() => applyTemplate(index, state.tone)}>{state.style === index ? '使用中' : '套用到工作台'}</button>
            </article>
          )
        })}
      </div>
    </div>
  )
}
