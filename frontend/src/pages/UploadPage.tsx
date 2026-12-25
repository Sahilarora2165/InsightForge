import { demoMode } from '../config'
import { useState, useCallback, useRef } from 'react'
import { useQuery, useQueries, useMutation, useQueryClient, queryOptions } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { useDropzone } from 'react-dropzone'
import {
  Upload, FileText, File, Trash2, RefreshCw, Download,
  CheckCircle, XCircle, Clock, Loader2, AlertCircle, FolderOpen,
} from 'lucide-react'
import { documentsApi, collectionsApi } from '../api'
import type { Document, DocumentListResponse, DocumentUploadResponse } from '../types'
import { useAuthStore } from '../store/authStore'
import toast from 'react-hot-toast'

const isIndexing = (status: Document['status']) => status === 'pending' || status === 'processing'

function documentUnavailable(error: unknown) {
  return isAxiosError(error) && [401, 403, 404].includes(error.response?.status ?? 0)
}

export default function UploadPage() {
  const queryClient = useQueryClient()
  const userId = useAuthStore(state => state.user?.id)
  const listKey = ['documents', 'upload', userId]
  const detailKey = (id: string) => ['document-upload-status', userId, id]
  const [transfers, setTransfers] = useState<Record<number, { filename: string; percent: number }>>({})
  const [accepted, setAccepted] = useState<Record<string, Document>>({})
  const [selectedCollectionId, setSelectedCollectionId] = useState<string>('')
  const nextTransfer = useRef(0)

  const { data: collectionsData } = useQuery({
    queryKey: ['collections', 'upload', userId],
    queryFn: () => collectionsApi.list(),
  })

  const { data, isLoading } = useQuery({
    queryKey: listKey,
    queryFn: () => documentsApi.list(1, 50),
    staleTime: 0,
  })

  const documents = new Map(Object.values(accepted).map(doc => [doc.id, doc]))
  data?.documents.forEach(doc => documents.set(doc.id, doc))
  const active = [...documents.values()].filter(doc => isIndexing(doc.status))
  const detailQueries = useQueries({
    queries: active.map(doc => queryOptions({
      queryKey: detailKey(doc.id),
      queryFn: ({ signal }) => documentsApi.get(doc.id, signal),
      staleTime: 0,
      retry: false,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      refetchInterval: (query) => {
        const { data: latest, error, dataUpdateCount, errorUpdateCount } = query.state
        if (documentUnavailable(error) || !isIndexing(latest?.status ?? doc.status)) return false
        return 1000 * 2 ** Math.min(4, Math.max(0, dataUpdateCount + errorUpdateCount - 1))
      },
    })),
  })

  const statusUnavailable = new Set<string>()
  active.forEach((doc, index) => {
    const result = detailQueries[index]
    if (documentUnavailable(result.error)) documents.delete(doc.id)
    else if (result.data) documents.set(doc.id, result.data)
    if (result.isError) statusUnavailable.add(doc.id)
  })
  const visibleDocuments = [...documents.values()].sort((a, b) => b.created_at.localeCompare(a.created_at))

  async function acceptDocument(document: Document) {
    await queryClient.cancelQueries({ queryKey: detailKey(document.id) })
    queryClient.setQueryData(detailKey(document.id), document)
    queryClient.setQueryData<DocumentListResponse>(listKey, current => current && ({
      ...current,
      documents: current.documents.map(doc => doc.id === document.id ? document : doc),
    }))
    setAccepted(current => ({ ...current, [document.id]: document }))
  }

  function refreshLists() {
    void queryClient.invalidateQueries({ queryKey: ['documents'] })
    void queryClient.invalidateQueries({ queryKey: ['collections'] })
  }

  async function reportJobError(error: unknown, fallback: string) {
    if (isAxiosError<DocumentUploadResponse>(error) && error.response?.status === 503) {
      const result = error.response.data
      if (result.document) {
        await acceptDocument(result.document)
        toast.error(result.message)
        return
      }
    }
    toast.error(fallback)
  }

  const uploadMutation = useMutation({
    mutationFn: ({ file, transferId, collectionId }: { file: File; transferId: number; collectionId: string | null }) =>
      documentsApi.upload(file, collectionId, percent => setTransfers(current => {
        const transfer = current[transferId]
        return transfer ? { ...current, [transferId]: { ...transfer, percent } } : current
      })),
    onSuccess: async (result) => {
      await acceptDocument(result.document)
      if (result.status === 'failed') toast.error(result.message)
      else toast.success(isIndexing(result.status) ? `${result.filename} queued` : `${result.filename} ready`)
    },
    onError: (error) => reportJobError(error, 'Could not accept upload'),
    onSettled: (_result, _error, { transferId }) => {
      setTransfers(current => {
        const remaining = { ...current }
        delete remaining[transferId]
        return remaining
      })
      refreshLists()
    },
  })

  const downloadMutation = useMutation({
    mutationFn: (document: Document) => documentsApi.download(document.id),
    onSuccess: (blob, document) => {
      const url = URL.createObjectURL(blob)
      const link = window.document.createElement('a')
      link.href = url
      link.download = document.original_filename
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    },
    onError: () => {
      toast.error('Download failed')
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['collections'] })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: documentsApi.delete,
    onSuccess: (_result, id) => {
      toast.success('Deleted')
      setAccepted(current => {
        const remaining = { ...current }
        delete remaining[id]
        return remaining
      })
      refreshLists()
    },
    onError: () => toast.error('Delete failed'),
  })

  const reprocessMutation = useMutation({
    mutationFn: documentsApi.reprocess,
    onSuccess: async (result) => {
      await acceptDocument(result.document)
      if (result.status === 'processed') toast.success('Document ready')
      else if (result.status === 'failed') toast.error(result.message)
      else toast.success('Reprocessing queued')
    },
    onError: (error) => reportJobError(error, 'Reprocess failed'),
    onSettled: refreshLists,
  })

  const { mutate: upload } = uploadMutation
  const onDrop = useCallback((files: File[]) => {
    files.forEach(file => {
      const transferId = nextTransfer.current++
      setTransfers(current => ({ ...current, [transferId]: { filename: file.name, percent: 0 } }))
      upload({ file, transferId, collectionId: selectedCollectionId || null })
    })
  }, [selectedCollectionId, upload])

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
      'text/markdown': ['.md'],
      'text/plain': ['.txt'],
    },
  })

  const getCollectionName = (collectionId: string | null) => {
    if (!collectionId) return 'Default'
    return collectionsData?.collections.find(c => c.id === collectionId)?.name || '—'
  }

  const statusIcon = (status: Document['status']) => ({
    processed: <CheckCircle size={13} style={{ color: '#4ade80' }} />,
    processing: <Loader2 size={13} className="animate-spin" style={{ color: '#60a5fa' }} />,
    pending:    <Clock size={13} style={{ color: '#fbbf24' }} />,
    failed:     <XCircle size={13} style={{ color: '#f87171' }} />,
  }[status])

  const statusLabel = (status: Document['status']) => ({
    processed: { label: 'Ready', color: '#4ade80' },
    processing: { label: 'Processing', color: '#60a5fa' },
    pending:    { label: 'Queued',   color: '#fbbf24' },
    failed:     { label: 'Failed',    color: '#f87171' },
  }[status])

  const fileIcon = (type: string) => ({
    pdf:  <FileText size={16} style={{ color: '#888' }} />,
    docx: <FileText size={16} style={{ color: '#888' }} />,
    md:   <FileText size={16} style={{ color: '#888' }} />,
  }[type] || <File size={16} style={{ color: '#555' }} />)

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return bytes + ' B'
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
  }

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-4">
      {/* Collection selector */}
      <div className="card p-4 flex items-center gap-3">
        <FolderOpen size={15} style={{ color: '#555' }} className="flex-shrink-0" />
        <div className="flex-1">
          <p className="text-xs font-medium mb-1" style={{ color: '#888' }}>Upload to Collection</p>
          <select
            value={selectedCollectionId}
            onChange={(e) => setSelectedCollectionId(e.target.value)}
            className="input px-2.5 py-1.5 text-xs"
            style={{ maxWidth: 280 }}
          >
            <option value="">My Documents (default)</option>
            {collectionsData?.collections.filter(c => !c.is_default).map(c => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Drop zone */}
      <div
        {...getRootProps()}
        className="rounded-xl border-2 border-dashed p-12 text-center cursor-pointer transition-all"
        style={{
          borderColor: isDragActive ? '#fff' : '#1a1a1a',
          background: isDragActive ? '#0a0a0a' : 'transparent',
        }}
      >
        <input {...getInputProps()} />
        <div className="flex flex-col items-center">
          <div className="w-12 h-12 rounded-xl flex items-center justify-center mb-4"
            style={{ background: '#0a0a0a', border: '1px solid #1a1a1a' }}>
            <Upload size={20} style={{ color: isDragActive ? '#fff' : '#555' }} />
          </div>
          <p className="text-sm font-medium mb-1" style={{ color: '#fff' }}>
            {isDragActive ? 'Drop to upload' : 'Drop files or click to upload'}
          </p>
          <p className="text-xs" style={{ color: '#555' }}>PDF, DOCX, MD, TXT · max 50MB</p>
        </div>
      </div>

      {/* Progress */}
      {Object.entries(transfers).length > 0 && (
        <div className="card p-4 space-y-3">
          {Object.entries(transfers).map(([id, { filename, percent }]) => (
            <div key={id}>
              <div className="flex justify-between mb-1.5">
                <span className="text-xs" style={{ color: '#888' }}>{filename}</span>
                <span className="text-xs font-mono" style={{ color: '#555' }}>{percent}%</span>
              </div>
              <div className="w-full h-0.5 rounded-full" style={{ background: '#1a1a1a' }}>
                <div className="h-0.5 rounded-full transition-all" style={{ width: `${percent}%`, background: '#fff' }} />
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Documents table */}
      <div className="card overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3" style={{ borderBottom: '1px solid #1a1a1a' }}>
          <span className="text-xs font-medium" style={{ color: '#888' }}>
            Documents <span className="font-mono" style={{ color: '#555' }}>({data?.total || 0})</span>
          </span>
        </div>

        {isLoading ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="animate-spin" size={18} style={{ color: '#555' }} />
          </div>
        ) : visibleDocuments.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 gap-2">
            <AlertCircle size={18} style={{ color: '#333' }} />
            <p className="text-xs" style={{ color: '#555' }}>No documents yet</p>
          </div>
        ) : (
          <div>
            {visibleDocuments.map((doc, idx) => {
              const sl = statusLabel(doc.status)
              return (
                <div key={doc.id}
                  className="flex items-center gap-3 px-4 py-3 transition-colors"
                  style={{ borderBottom: idx < (visibleDocuments.length - 1) ? '1px solid #1a1a1a' : 'none' }}
                  onMouseEnter={e => (e.currentTarget.style.background = '#0a0a0a')}
                  onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                >
                  <div className="flex-shrink-0">{fileIcon(doc.file_type)}</div>

                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium truncate" style={{ color: '#fff' }}>
                      {doc.original_filename}
                    </p>
                    <div className="flex items-center gap-3 mt-0.5 text-xs" style={{ color: '#555' }}>
                      <span>{formatSize(doc.file_size)}</span>
                      {doc.page_count && <span>{doc.page_count}p</span>}
                      <span className="flex items-center gap-1">
                        <FolderOpen size={10} />{getCollectionName(doc.collection_id)}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 flex-shrink-0">
                    {statusIcon(doc.status)}
                    <span className="text-xs font-mono" style={{ color: sl?.color }} title={doc.error_message ?? undefined}>{sl?.label}</span>
                    {statusUnavailable.has(doc.id) && <span className="text-xs">Status unavailable</span>}
                  </div>

                  <div className="flex items-center gap-0.5 flex-shrink-0">
                    <button onClick={() => downloadMutation.mutate(doc)}
                      disabled={downloadMutation.isPending}
                      className="btn-ghost p-1.5" title="Download">
                      <Download size={13} />
                    </button>
                    {doc.status === 'failed' && doc.can_reprocess && (
                      <button onClick={() => reprocessMutation.mutate(doc.id)}
                        disabled={reprocessMutation.isPending}
                        className="btn-ghost p-1.5 disabled:opacity-40" title="Retry processing" aria-label={`Retry processing ${doc.original_filename}`}>
                        <RefreshCw size={13} />
                      </button>
                    )}
                    {!demoMode && (
                      <button
                        onClick={() => { if (confirm('Delete this document?')) deleteMutation.mutate(doc.id) }}
                        disabled={deleteMutation.isPending}
                        className="btn-danger p-1.5 disabled:opacity-40" title="Delete">
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}