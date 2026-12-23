import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { collectionsApi, documentsApi } from '../api'
import UploadPage from '../pages/UploadPage'
import type { Document, DocumentUploadResponse } from '../types'

vi.mock('../api', () => ({
  collectionsApi: { list: vi.fn() },
  documentsApi: { list: vi.fn(), get: vi.fn(), upload: vi.fn(), reprocess: vi.fn() },
}))

vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }))

function document(id: string, status: Document['status'], canReprocess = true): Document {
  return {
    id, status, can_reprocess: canReprocess, filename: 'shared.txt', original_filename: 'shared.txt',
    file_type: 'txt', file_size: 40, error_message: null, page_count: null, chunk_count: 0,
    uploaded_by: 'user', collection_id: null, processed_at: null, created_at: '2026-01-01T00:00:00Z',
  }
}

function receipt(doc: Document): DocumentUploadResponse {
  return {
    id: doc.id, filename: doc.filename, status: doc.status, document: doc,
    collection_id: doc.collection_id, message: 'Accepted',
  }
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><UploadPage /></QueryClientProvider>)
}

function list(...docs: Document[]) {
  vi.mocked(documentsApi.list).mockResolvedValue(
    { documents: docs, total: docs.length, page: 1, per_page: 50, pages: 1 },
  )
}

describe('UploadPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(collectionsApi.list).mockResolvedValue({ collections: [], total: 0 })
  })

  afterEach(() => { vi.useRealTimers() })

  it('keeps same-name transfers separate and watches accepted documents by server ID', async () => {
    list()
    const accepted = new Map<string, (value: DocumentUploadResponse) => void>()
    vi.mocked(documentsApi.upload).mockImplementation(async (file, _collection, progress) => {
      progress?.(file.size * 10)
      return new Promise(resolve => accepted.set(String(file.size), resolve))
    })
    vi.mocked(documentsApi.get).mockImplementation(async (id) => document(id, 'pending'))
    const view = mount()
    fireEvent.change(view.container.querySelector('input[type=file]')!, {
      target: { files: [
        new File(['first'], 'shared.txt', { type: 'text/plain' }),
        new File(['next'], 'shared.txt', { type: 'text/plain' }),
      ] },
    })
    expect(await screen.findByText('50%')).toBeInTheDocument()
    expect(screen.getByText('40%')).toBeInTheDocument()
    await act(async () => accepted.get('5')?.(receipt(document('first', 'pending'))))
    expect(await screen.findByText('Queued')).toBeInTheDocument()
    expect(screen.getByText('40%')).toBeInTheDocument()
    expect(screen.queryByText('50%')).toBeNull()
    await act(async () => accepted.get('4')?.(receipt(document('second', 'pending'))))
    await waitFor(() => expect(screen.getAllByText('Queued')).toHaveLength(2))
    expect(vi.mocked(documentsApi.get).mock.calls.map(([id]) => id))
      .toEqual(expect.arrayContaining(['first', 'second']))
  })

  it('resumes status after a fresh mount and stops polling after ready', async () => {
    list(document('persisted', 'pending'))
    vi.mocked(documentsApi.get)
      .mockResolvedValueOnce(document('persisted', 'processing'))
      .mockResolvedValue(document('persisted', 'processed'))
    vi.useFakeTimers()
    mount()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    await act(async () => { await vi.advanceTimersByTimeAsync(20) })
    expect(screen.getByText('Processing')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(1100) })
    expect(screen.getByText('Ready')).toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })
    expect(documentsApi.get).toHaveBeenCalledTimes(2)
    expect(documentsApi.list).toHaveBeenCalledTimes(1)
  })

  it('backs off existing jobs and aborts their request on unmount', async () => {
    list(document('persisted', 'pending'))
    let activeSignal: AbortSignal | undefined
    vi.mocked(documentsApi.get)
      .mockResolvedValueOnce(document('persisted', 'pending'))
      .mockResolvedValueOnce(document('persisted', 'pending'))
      .mockImplementation((_id, signal) => {
        activeSignal = signal
        return new Promise(() => {})
      })
    vi.useFakeTimers()
    const view = mount()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(documentsApi.get).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1100) })
    expect(documentsApi.get).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(documentsApi.get).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(1100) })
    expect(documentsApi.get).toHaveBeenCalledTimes(3)
    view.unmount()
    expect(activeSignal?.aborted).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })
    expect(documentsApi.get).toHaveBeenCalledTimes(3)
  })

  it('retries the permitted failed row by ID even when another row has the same filename', async () => {
    list(document('writable', 'failed'), document('readonly', 'failed', false))
    vi.mocked(documentsApi.reprocess).mockImplementation(async (id) => {
      const pending = document(id, 'pending')
      list(pending, document('readonly', 'failed', false))
      return receipt(pending)
    })
    vi.mocked(documentsApi.get).mockResolvedValue(document('writable', 'processed'))
    mount()
    expect(await screen.findAllByText('Failed')).toHaveLength(2)
    const retry = screen.getByRole('button', { name: 'Retry processing shared.txt' })
    expect(documentsApi.get).not.toHaveBeenCalled()
    fireEvent.click(retry)
    expect(await screen.findByText('Ready')).toBeInTheDocument()
    expect(vi.mocked(documentsApi.reprocess).mock.calls.map(([id]) => id)).toEqual(['writable'])
    expect(screen.queryByRole('button', { name: 'Retry processing shared.txt' })).toBeNull()
  })
})
