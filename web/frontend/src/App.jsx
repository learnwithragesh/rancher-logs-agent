import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { streamChat, resetSession } from './api'
import './App.css'

const SESSION_KEY = 'rca-session-id'

const SUGGESTIONS = [
  'List the log files and their time ranges',
  'Summarize the errors grouped by message',
  'Which flows are the slowest, and is the cause upstream?',
  'Give me the HTTP status breakdown',
]

function newSessionId() {
  return (crypto.randomUUID && crypto.randomUUID()) || String(Date.now())
}

export default function App() {
  const [sessionId, setSessionId] = useState(
    () => localStorage.getItem(SESSION_KEY) || newSessionId()
  )
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text:
        "Hi — I'm the RCA agent for the designer-server logs. Ask me about errors, " +
        'slow flows, a specific transaction, or HTTP status codes.',
      tools: [],
    },
  ])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const scrollRef = useRef(null)

  useEffect(() => {
    localStorage.setItem(SESSION_KEY, sessionId)
  }, [sessionId])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages, busy])

  async function send(text) {
    const question = (text ?? input).trim()
    if (!question || busy) return

    setInput('')
    setBusy(true)
    setMessages((m) => [
      ...m,
      { role: 'user', text: question },
      { role: 'assistant', text: '', tools: [] },
    ])

    try {
      await streamChat({
        sessionId,
        message: question,
        onEvent: (ev) => {
          if (ev.type === 'session' && ev.session_id) {
            setSessionId(ev.session_id)
          } else if (ev.type === 'text') {
            setMessages((m) => patchLast(m, (last) => ({ ...last, text: last.text + ev.text })))
          } else if (ev.type === 'tool') {
            setMessages((m) =>
              patchLast(m, (last) => ({ ...last, tools: [...(last.tools || []), ev.name] }))
            )
          } else if (ev.type === 'error') {
            setMessages((m) =>
              patchLast(m, (last) => ({
                ...last,
                text: (last.text ? last.text + '\n\n' : '') + `⚠️ ${ev.message}`,
              }))
            )
          }
        },
      })
    } catch (err) {
      setMessages((m) =>
        patchLast(m, (last) => ({ ...last, text: (last.text || '') + `\n\n⚠️ ${err.message}` }))
      )
    } finally {
      setBusy(false)
    }
  }

  async function clearChat() {
    if (busy) return
    await resetSession(sessionId).catch(() => {})
    const fresh = newSessionId()
    setSessionId(fresh)
    setMessages([
      { role: 'assistant', text: 'Conversation cleared. Ask me anything about the logs.', tools: [] },
    ])
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="dot" />
          <div>
            <h1>RCA Agent</h1>
            <p>designer-server log analysis</p>
          </div>
        </div>
        <button className="ghost" onClick={clearChat} disabled={busy}>
          New chat
        </button>
      </header>

      <main className="messages" ref={scrollRef}>
        {messages.map((m, i) => (
          <Message key={i} message={m} streaming={busy && i === messages.length - 1} />
        ))}

        {messages.length <= 1 && (
          <div className="suggestions">
            {SUGGESTIONS.map((s) => (
              <button key={s} onClick={() => send(s)} disabled={busy}>
                {s}
              </button>
            ))}
          </div>
        )}
      </main>

      <footer className="composer">
        <textarea
          value={input}
          placeholder="Ask about errors, slow flows, a transactionId…"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              send()
            }
          }}
          rows={1}
          disabled={busy}
        />
        <button className="send" onClick={() => send()} disabled={busy || !input.trim()}>
          {busy ? '…' : 'Send'}
        </button>
      </footer>
    </div>
  )
}

function patchLast(messages, fn) {
  const copy = messages.slice()
  copy[copy.length - 1] = fn(copy[copy.length - 1])
  return copy
}

function Message({ message, streaming }) {
  const { role, text, tools } = message
  const empty = !text && (!tools || tools.length === 0)
  return (
    <div className={`row ${role}`}>
      <div className="avatar">{role === 'user' ? 'You' : 'RCA'}</div>
      <div className="bubble">
        {tools && tools.length > 0 && (
          <div className="tools">
            {tools.map((t, i) => (
              <span className="chip" key={i}>
                {prettyTool(t)}
              </span>
            ))}
          </div>
        )}
        {text &&
          (role === 'assistant' ? (
            <div className="text markdown">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
            </div>
          ) : (
            <div className="text">{text}</div>
          ))}
        {streaming && empty && <Typing />}
        {streaming && !empty && <span className="cursor">▍</span>}
      </div>
    </div>
  )
}

function prettyTool(name) {
  // mcp__logs__slow_flows -> "slow_flows" ; built-ins keep their name.
  const parts = name.split('__')
  return '🔧 ' + parts[parts.length - 1]
}

function Typing() {
  return (
    <div className="typing">
      <span /> <span /> <span />
    </div>
  )
}
