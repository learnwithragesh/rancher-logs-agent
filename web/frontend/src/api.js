// Streaming chat client. POSTs to /api/chat and parses the text/event-stream
// response (sse-starlette emits "data: {json}\n\n" frames). EventSource only
// supports GET, so we read the body stream manually.

export async function streamChat({ sessionId, message, onEvent, signal }) {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, message }),
    signal,
  })

  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => '')
    throw new Error(`chat request failed (${res.status}) ${text}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const handleFrame = (frame) => {
    // A frame may have multiple `data:` lines; SSE concatenates them with \n.
    const dataLines = []
    for (const line of frame.split(/\r\n|\n|\r/)) {
      if (line.startsWith('data:')) dataLines.push(line.slice(5).replace(/^ /, ''))
    }
    if (!dataLines.length) return // ": ping" comments, empty keep-alives
    const payload = dataLines.join('\n').trim()
    if (!payload) return
    try {
      onEvent(JSON.parse(payload))
    } catch {
      /* ignore non-JSON keep-alives */
    }
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    // Frames are separated by a blank line. sse-starlette uses CRLF, EventSource
    // spec allows LF — split on either so both work.
    const frames = buffer.split(/\r\n\r\n|\n\n|\r\r/)
    buffer = frames.pop() ?? '' // keep the trailing (possibly incomplete) frame
    for (const frame of frames) handleFrame(frame)
  }

  // Flush any final frame that wasn't terminated by a blank line.
  if (buffer.trim()) handleFrame(buffer)
}

export async function resetSession(sessionId) {
  await fetch('/api/reset', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId }),
  })
}
