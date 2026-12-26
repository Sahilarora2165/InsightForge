import { expect, it, vi } from 'vitest'
import { readAskStream } from './askStream'

const encoder = new TextEncoder()
const final = {
  answer: 'Café: "validated"', citations: [], session_id: 'session', qa_id: null,
}
const event = (name: string, data: object) =>
  `event: ${name}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`

it('decodes split UTF-8, quoted text and split frame boundaries', async () => {
  const wire = encoder.encode(event('draft', { chunk: 'Café: "draft"' })
    + event('progress', { stage: 'invented answer' })
    + event('progress', { stage: 'generating', chunk: 'private' }) + event('final', final))
  const body = new ReadableStream({
    start(controller) {
      for (const byte of wire) controller.enqueue(Uint8Array.of(byte))
      controller.close()
    },
  })
  const progress = vi.fn()
  await expect(readAskStream(body, new AbortController().signal, progress)).resolves.toEqual(final)
  expect(progress.mock.calls).toEqual([['Generating answer']])
})

it('cancels a pending read and ignores frames after abort', async () => {
  const cancel = vi.fn()
  const abort = new AbortController()
  const progress = vi.fn(() => abort.abort())
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(
        event('progress', { stage: 'searching' }) + event('progress', { stage: 'verifying' }) + event('final', final),
      ))
    },
    cancel,
  })
  await expect(readAskStream(body, abort.signal, progress)).rejects.toMatchObject({ name: 'AbortError' })
  expect(progress.mock.calls).toEqual([['Searching authorized documents']])
  expect(cancel).toHaveBeenCalledTimes(1)
})

it('rejects a truncated response after a provisional event', async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(event('draft', { chunk: 'draft' })))
      controller.close()
    },
  })
  await expect(readAskStream(body, new AbortController().signal, vi.fn()))
    .rejects.toThrow('before its final event')
})
