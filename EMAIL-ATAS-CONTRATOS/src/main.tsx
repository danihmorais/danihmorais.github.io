import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import logo from './assets/logo.png'

const DEFAULT_SUBJECT = 'INSTRUMENTO CONTRATUAL (SÃO FRANCISCO - SP)'
const DEFAULT_BODY_HTML = '<p>Prezados,</p><p>Anexo instrumento contratual para assinatura.</p><p><strong>Prazo: 02 (dois) dias úteis</strong></p><p>Atenciosamente,</p><p>Setor de Licitações e Contratos de São Francisco - SP.</p>'
const API_URL = `${import.meta.env.VITE_API_URL}/email/api`
const LEGACY_SETTINGS_KEY = 'enviador-atas-contratos.smtp-settings'
const THEME_STORAGE_KEY = 'app_theme'
const BLOCKED_RECIPIENT_EMAILS = new Set(['prefeitura@saofrancisco.sp.gov.br'])
const MAX_PDF_BYTES = 40 * 1024 * 1024

type Document = { file: File; recipient: string; error?: string }
type SendResult = {
  sent?: { filename: string; recipient: string }[]
  failures?: { filename: string; error: string; uncertain?: boolean }[]
  session_expired?: boolean
  detail?: string
}

function isBlockedRecipient(email: string): boolean {
  return BLOCKED_RECIPIENT_EMAILS.has(email.trim().toLowerCase())
}

function chunkBySize<T>(items: T[], getSize: (item: T) => number, maxBytes: number): T[][] {
  const chunks: T[][] = []
  let current: T[] = []
  let currentSize = 0
  for (const item of items) {
    const size = getSize(item)
    if (current.length && currentSize + size > maxBytes) {
      chunks.push(current)
      current = []
      currentSize = 0
    }
    current.push(item)
    currentSize += size
  }
  if (current.length) chunks.push(current)
  return chunks
}

async function fetchWithTimeout(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs)
  try {
    return await fetch(url, { ...init, signal: controller.signal })
  } finally {
    clearTimeout(timeoutId)
  }
}

function App() {
  const inputRef = useRef<HTMLInputElement>(null)
  const editorRef = useRef<HTMLDivElement>(null)
  const [documents, setDocuments] = useState<Document[]>([])
  const [token, setToken] = useState<string | null>(null)
  const [connectedUser, setConnectedUser] = useState('')
  const [appPassword, setAppPassword] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [subject, setSubject] = useState(DEFAULT_SUBJECT)
  const [bodyHtml, setBodyHtml] = useState(DEFAULT_BODY_HTML)
  const [extracting, setExtracting] = useState(false)
  const [sending, setSending] = useState(false)
  const [notice, setNotice] = useState('')
  const [theme, setTheme] = useState<'light' | 'dark'>('light')

  useEffect(() => {
    try {
      localStorage.removeItem(LEGACY_SETTINGS_KEY)
      const savedTheme = localStorage.getItem(THEME_STORAGE_KEY)
      const initialTheme = savedTheme === 'dark' || savedTheme === 'light' ? savedTheme : 'light'
      document.documentElement.setAttribute('data-theme', initialTheme)
      setTheme(initialTheme)
    } catch { /* armazenamento indisponível */ }
  }, [])

  useEffect(() => {
    if (!token) return
    const endSession = () => {
      fetch(API_URL + '/disconnect', {
        method: 'POST',
        headers: { 'X-Email-Token': token },
        keepalive: true,
      }).catch(() => {})
    }
    window.addEventListener('pagehide', endSession)
    return () => window.removeEventListener('pagehide', endSession)
  }, [token])

  async function connect() {
    if (connecting || token || !appPassword.trim()) return
    setConnecting(true)
    setNotice('Conectando ao webmail institucional…')
    try {
      const response = await fetchWithTimeout(API_URL + '/connect', {
        method: 'POST',
        headers: { 'X-Email-App-Password': appPassword },
      }, 45000)
      const result = await response.json() as { token?: string; username?: string; detail?: string }
      if (!response.ok || !result.token) throw new Error(result.detail || `Não foi possível conectar (HTTP ${response.status}).`)
      setToken(result.token)
      setAppPassword('')
      setConnectedUser(result.username || 'Conta institucional')
      setNotice('Conectado ao webmail institucional.')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Falha ao conectar ao webmail.')
    } finally {
      setConnecting(false)
    }
  }

  async function disconnect() {
    if (token) {
      try {
        await fetchWithTimeout(API_URL + '/disconnect', {
          method: 'POST',
          headers: { 'X-Email-Token': token },
        }, 15000)
      } catch { /* expira automaticamente no servidor */ }
    }
    setToken(null)
    setConnectedUser('')
    setNotice('Sessão do webmail encerrada.')
  }

  const alternarTema = () => {
    const nextTheme = theme === 'dark' ? 'light' : 'dark'
    document.documentElement.setAttribute('data-theme', nextTheme)
    setTheme(nextTheme)
    try { localStorage.setItem(THEME_STORAGE_KEY, nextTheme) } catch { /* armazenamento indisponível */ }
  }

  function formatEmail(command: 'bold' | 'italic' | 'insertUnorderedList' | 'insertOrderedList') {
    editorRef.current?.focus()
    document.execCommand(command)
    setBodyHtml(editorRef.current?.innerHTML || '')
  }

  async function addFiles(files: FileList | null) {
    if (!files?.length) return
    if (!token) return setNotice('Conecte-se ao webmail institucional antes de adicionar documentos.')
    const selected = Array.from(files)
    const validPdfs = selected.filter(file => file.name.toLowerCase().endsWith('.pdf'))
    const oversized = validPdfs.filter(file => file.size > MAX_PDF_BYTES)
    const valid = validPdfs.filter(file => file.size <= MAX_PDF_BYTES)
    if (oversized.length) {
      setNotice(`${oversized.length} PDF(s) excedem o limite de ${(MAX_PDF_BYTES / 1024 / 1024).toFixed(1)} MB e foram ignorados.`)
    }
    if (!valid.length) {
      if (!oversized.length) setNotice('Selecione arquivos no formato PDF.')
      return
    }
    setExtracting(true); setNotice('Lendo os e-mails institucionais nos PDFs…')
    const batches = chunkBySize(valid, file => file.size, MAX_PDF_BYTES)
    const results: { filename: string; recipient: string | null; error?: string }[] = []
    try {
      for (let i = 0; i < batches.length; i++) {
        if (batches.length > 1) setNotice(`Lendo os e-mails institucionais nos PDFs… (${results.length + batches[i].length}/${valid.length})`)
        const form = new FormData()
        batches[i].forEach(file => form.append('files', file))
        const response = await fetchWithTimeout(`${API_URL}/extract-recipients`, {
          method: 'POST',
          headers: { 'X-Email-Token': token },
          body: form,
        }, 60000)
        if (!response.ok) throw new Error(`Servidor respondeu ${response.status}.`)
        const batchResults: { filename: string; recipient: string | null; error?: string }[] = await response.json()
        results.push(...batchResults)
      }
      const newDocs = valid.map((file, index) => {
        const extractedRecipient = results[index]?.recipient || ''
        const blocked = isBlockedRecipient(extractedRecipient)
        return {
          file,
          recipient: blocked ? '' : extractedRecipient,
          error: blocked
            ? 'Este endereço está bloqueado como destinatário.'
            : results[index]?.error || (!extractedRecipient ? 'Segundo “E-mail institucional” não localizado ou endereço bloqueado.' : undefined),
        }
      })
      setDocuments(old => [...old, ...newDocs]); setNotice('Revise os destinatários antes de enviar.')
    } catch (error) {
      setNotice(error instanceof DOMException && error.name === 'AbortError'
        ? 'O servidor demorou demais para responder (pode estar "acordando" no Render — tente novamente em instantes).'
        : 'Não foi possível analisar os documentos. Verifique se o backend está em execução.')
    } finally { setExtracting(false); if (inputRef.current) inputRef.current.value = '' }
  }

  async function send() {
    if (!token) return setNotice('Conecte-se ao webmail institucional antes de enviar.')
    if (!documents.length) return setNotice('Adicione pelo menos um PDF.')
    if (documents.some(d => isBlockedRecipient(d.recipient))) return setNotice('prefeitura@saofrancisco.sp.gov.br nunca pode ser destinatário. Corrija o campo antes de enviar.')
    if (documents.some(d => !d.recipient)) return setNotice('Informe ou corrija todos os destinatários antes de enviar.')
    setSending(true)
    setNotice('Enviando os e-mails individualmente pelo webmail institucional…')
    const batches = chunkBySize(documents, d => d.file.size, MAX_PDF_BYTES)
    const sent: { filename: string; recipient: string }[] = []
    const failures: { filename: string; error: string }[] = []
    let expired = false
    try {
      for (const batch of batches) {
        const form = new FormData()
        batch.forEach(d => form.append('files', d.file, d.file.name))
        form.append('recipients', JSON.stringify(batch.map(d => d.recipient.trim())))
        form.append('subject', subject)
        form.append('body_html', bodyHtml)
        const response = await fetchWithTimeout(API_URL + '/send', {
          method: 'POST',
          headers: { 'X-Email-Token': token },
          body: form,
        }, 180000)
        const result = await response.json() as SendResult
        if (!response.ok) {
          if (response.status === 401) {
            setToken(null)
            setConnectedUser('')
          }
          throw new Error(result.detail || `Servidor respondeu ${response.status}.`)
        }
        sent.push(...(result.sent || []))
        failures.push(...(result.failures || []))
        if (result.session_expired) {
          expired = true
          break
        }
      }
      if (expired) {
        setToken(null)
        setConnectedUser('')
      }
      setNotice(failures.length
        ? `${sent.length} enviado(s). Falharam: ${failures.map(f => `${f.filename} — ${f.error}`).join('; ')}${expired ? ' Conecte-se novamente.' : ''}`
        : `${sent.length} e-mail(s) enviado(s) com sucesso.`)
    } catch (error) {
      const partial = sent.length || failures.length ? ` (${sent.length} já enviado(s) antes da falha)` : ''
      setNotice((error instanceof DOMException && error.name === 'AbortError'
        ? 'O envio demorou demais ou não foi confirmado. Confira Itens Enviados antes de repetir.'
        : error instanceof Error ? error.message : 'Falha no envio.') + partial)
    } finally {
      setSending(false)
    }
  }

  return <main>
    <header className="app-header">
      <a className="back-link" href="/" aria-label="Voltar para a página inicial">← <span>Voltar</span></a>
      <div className="header-title"><img src={logo} alt="" /><div><h1>Envio de instrumentos contratuais</h1><p className="sub">Envie atas e contratos em lote, com um e-mail individual por documento.</p></div></div>
      <div className="header-actions">
        <button type="button" className="theme-toggle" onClick={alternarTema} title="Alternar modo claro/escuro" aria-label="Alternar modo claro/escuro">{theme === 'dark' ? '☀️' : '🌙'}</button>
      </div>
    </header>
    <section className="card">
      <div className="section-title"><span>1</span><div><h2>Webmail institucional</h2><p>A conta institucional já está configurada no servidor. Não é necessário informar usuário, senha ou servidor SMTP.</p></div></div>
      {!token && <label>Código de acesso<input type="password" autoComplete="current-password" value={appPassword} onChange={e => setAppPassword(e.target.value)} placeholder="Código fornecido aos usuários autorizados" /></label>}
      <div className="settings-action">
        <div><strong>{token ? `Conectado: ${connectedUser}` : 'Desconectado'}</strong><p className="privacy">A sessão fica no backend e expira após 30 minutos sem atividade.</p></div>
        {token
          ? <button className="secondary" type="button" onClick={disconnect} disabled={sending}>Desconectar</button>
          : <button className="secondary" type="button" onClick={connect} disabled={connecting || !appPassword.trim()}>{connecting ? 'Conectando…' : 'Conectar webmail'}</button>}
      </div>
    </section>
    <section className="card">
      <div className="section-title"><span>2</span><div><h2>Documentos e destinatários</h2><p>O sistema usa o segundo resultado de “E-mail institucional” encontrado em cada PDF.</p></div></div>
      <div className={`upload${extracting ? ' is-loading' : ''}`}>
        <input ref={inputRef} type="file" accept="application/pdf" multiple disabled={!token || extracting || sending} onChange={e => addFiles(e.target.files)} />
        {extracting
          ? <><div className="upload-spinner" role="status" aria-label="Lendo PDFs" /><strong>Lendo os PDFs…</strong><small>Isso pode levar alguns segundos.</small></>
          : <><strong>Selecionar PDFs</strong><small>Você pode selecionar vários contratos ou atas.</small></>}
      </div>
      {documents.length > 0 && <div className="documents">{documents.map((doc, index) => <div className="doc" key={`${doc.file.name}-${index}`}><div><strong>{doc.file.name}</strong><small>{(doc.file.size / 1024 / 1024).toFixed(2)} MB {doc.error && <em>{doc.error}</em>}</small></div><input aria-label={`Destinatário de ${doc.file.name}`} value={doc.recipient} placeholder="destinatario@instituicao.gov.br" onChange={e => {
        const recipient = e.target.value
        setDocuments(all => all.map((d, i) => i === index ? {
          ...d,
          recipient,
          error: isBlockedRecipient(recipient) ? 'Este endereço está bloqueado como destinatário.' : undefined,
        } : d))
      }}/><button className="remove" onClick={() => setDocuments(all => all.filter((_, i) => i !== index))} aria-label="Remover documento">×</button></div>)}</div>}
    </section>
    <section className="card">
      <div className="section-title"><span>3</span><div><h2>Mensagem</h2><p>O assunto e o texto já vêm preenchidos e podem ser ajustados.</p></div></div>
      <label>Assunto<input value={subject} onChange={e => setSubject(e.target.value)} /></label>
      <label>Corpo do e-mail</label>
      <div className="rich-editor" role="group" aria-label="Editor do corpo do e-mail">
        <div className="editor-toolbar" role="toolbar" aria-label="Formatação do texto">
          <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => formatEmail('bold')} title="Negrito"><strong>N</strong></button>
          <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => formatEmail('italic')} title="Itálico"><em>I</em></button>
          <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => formatEmail('insertUnorderedList')} title="Lista com marcadores">• Lista</button>
          <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => formatEmail('insertOrderedList')} title="Lista numerada">1. Lista</button>
        </div>
        <div ref={editorRef} className="editor-content" contentEditable suppressContentEditableWarning role="textbox" aria-multiline="true" onInput={e => setBodyHtml(e.currentTarget.innerHTML)} dangerouslySetInnerHTML={{ __html: bodyHtml }} />
      </div>
    </section>
    <footer><p className={notice.includes('sucesso') || notice.includes('Conectado ao webmail') ? 'success' : ''}>{notice}</p><button className="send" disabled={!token || connecting || extracting || sending} onClick={send}>{sending ? 'Enviando…' : `Enviar ${documents.length || ''} ${documents.length === 1 ? 'documento' : 'documentos'}`}</button></footer>
  </main>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
