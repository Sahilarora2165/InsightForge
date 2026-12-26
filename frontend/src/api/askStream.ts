import type { AskResponse } from '../types'

export class AskStreamError extends Error {}

export async function readAskStream(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  onProgress: (label: string) => void,
): Promise<AskResponse> {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  const cancel = () => { void reader.cancel().catch(() => undefined) }
  signal.addEventListener('abort', cancel, { once: true })
  let buffer = ''
  try {
    while (true) {
      signal.throwIfAborted()
      const { value, done } = await reader.read()
      signal.throwIfAborted()
      if (done) throw new Error('Answer stream ended before its final event')
      buffer += decoder.decode(value, { stream: true })
      for (let boundary = /\r?\n\r?\n/.exec(buffer); boundary; boundary = /\r?\n\r?\n/.exec(buffer)) {
        signal.throwIfAborted()
        const lines = buffer.slice(0, boundary.index).split(/\r?\n/)
        buffer = buffer.slice(boundary.index + boundary[0].length)
        const kind = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
        const data = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n')
        if (!data) continue
        const event = JSON.parse(data)
        if (kind === 'progress') {
          // Only local labels may appear before final, including during rolling upgrades.
          switch (event.stage) {
            case 'searching': onProgress('Searching authorized documents'); break
            case 'generating': onProgress('Generating answer'); break
            case 'verifying': onProgress('Verifying citations'); break
          }
        }
        if (kind === 'error') throw new AskStreamError('Could not answer the question')
        if (kind === 'final') {
          if (typeof event.answer !== 'string' || !Array.isArray(event.citations)
            || typeof event.session_id !== 'string'
            || !(event.qa_id === null || typeof event.qa_id === 'string')) {
            throw new Error('Invalid final answer')
          }
          return event
        }
      }
    }
  } finally {
    signal.removeEventListener('abort', cancel)
    cancel()
    reader.releaseLock()
  }
}
