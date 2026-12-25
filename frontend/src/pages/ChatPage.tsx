import { useState, useRef, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Send, ThumbsUp, ThumbsDown, Copy, FileText,
  ChevronRight, Plus, Loader2, FolderOpen, ChevronDown,
  Download, RefreshCw, X,
} from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import DOMPurify from 'dompurify'
import { askApi, feedbackApi, collectionsApi, HISTORY_REFRESH_MS } from '../api'
import { useUIStore } from '../store/uiStore'
import { useAuthStore } from '../store/authStore'
import type { AskRequest, ChatMessage } from '../types'
import toast from 'react-hot-toast'

export default function ChatPage() {
  const queryClient = useQueryClient()
  const { currentSessionId, currentCollectionId } = useUIStore()
  const userId = useAuthStore(state => state.user?.id)
  const [question, setQuestion] = useState('')
  const [completed, setCompleted] = useState<ChatMessage | null>(null)
  const [pending, setPending] = useState<{ question: string; draft: string } | null>(null)
  const [failedRequest, setFailedRequest] = useState<AskRequest | null>(null)
  const activeAsk = useRef<AbortController | null>(null)
  const [citationSelection, setCitationSelection] = useState<{ messageId: string; index: number } | null>(null)
  const [collectionDropdownOpen, setCollectionDropdownOpen] = useState(false)
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const historyKey = ['chatHistory', userId]
  const sessionsKey = ['chatSessions', userId]

  const { data: collectionsData } = useQuery({
    queryKey: ['collections', userId],
    queryFn: () => collectionsApi.list(),
    enabled: !!userId,
  })
  const historyQuery = useQuery({
    queryKey: [...historyKey, currentSessionId],
    queryFn: () => askApi.getHistory(currentSessionId || undefined),
    enabled: !!userId && !!currentSessionId,
    refetchOnMount: 'always',
    refetchInterval: HISTORY_REFRESH_MS,
    retry: false,
  })
  const sessionsQuery = useQuery({
    queryKey: sessionsKey,
    queryFn: () => askApi.getSessions(),
    enabled: !!userId,
    refetchOnMount: 'always',
    refetchInterval: HISTORY_REFRESH_MS,
  })
  const historyData = historyQuery.data
  const activeHistory = historyQuery.isFetchedAfterMount && !historyQuery.isError
    && historyData?.session_id === currentSessionId && historyData.collection_id === currentCollectionId
    ? historyData.messages : undefined
  const sessions = sessionsQuery.isFetchedAfterMount && !sessionsQuery.isError
    ? (sessionsQuery.data?.sessions || []) : []
  const selectedCitation = !historyQuery.isFetching && citationSelection
    ? activeHistory?.find(message => message.id === citationSelection.messageId)?.citations[citationSelection.index]
    : undefined
  const passage = selectedCitation?.passage ?? selectedCitation?.text_snippet ?? ''
  const quote = selectedCitation?.quote
  const quoteStart = quote ? passage.indexOf(quote) : -1
  const currentCollection = collectionsData?.collections.find(c => c.id === currentCollectionId)
  const collectionLabel = currentCollectionId ? (currentCollection?.name || 'Collection unavailable') : 'All Documents'

  const refreshConversation = () => {
    void queryClient.invalidateQueries({ queryKey: historyKey })
    void queryClient.invalidateQueries({ queryKey: sessionsKey })
    void queryClient.invalidateQueries({ queryKey: ['qa-history', userId] })
  }

  const stopAsk = () => {
    activeAsk.current?.abort()
    activeAsk.current = null
    setPending(null)
  }

  useEffect(() => () => {
    activeAsk.current?.abort()
    activeAsk.current = null
  }, [userId])

  const openChat = (sessionId: string | null, collectionId: string | null) => {
    stopAsk()
    setFailedRequest(null)
    useUIStore.setState({ currentSessionId: sessionId, currentCollectionId: collectionId })
    setQuestion('')
    setCompleted(null)
    setCitationSelection(null)
    setCollectionDropdownOpen(false)
    inputRef.current?.focus()
    if (sessionId) {
      void queryClient.invalidateQueries({ queryKey: [...historyKey, sessionId] })
    }
  }

  const submitAsk = async (request: AskRequest) => {
    if (activeAsk.current) return
    const controller = new AbortController()
    activeAsk.current = controller
    setPending({ question: request.question, draft: '' })
    setFailedRequest(null)
    setCompleted(null)
    const isCurrent = () => activeAsk.current === controller && !controller.signal.aborted
      && useAuthStore.getState().user?.id === userId
    try {
      const response = await askApi.stream(request, controller.signal, chunk => {
        if (isCurrent()) {
          setPending(current => current && {
            ...current, draft: current.draft ? `${current.draft} ${chunk}` : chunk,
          })
        }
      }, () => {
        if (isCurrent()) setPending({ question: request.question, draft: '' })
      })
      if (!isCurrent()) return
      useUIStore.setState({
        currentSessionId: response.session_id,
        currentCollectionId: response.collection_id,
      })
      const message: ChatMessage = {
        id: response.qa_id ?? `refusal-${response.session_id}`,
        question: request.question,
        answer: response.answer,
        citations: response.citations,
        feedback: null,
        created_at: new Date().toISOString(),
      }
      setCompleted(message)
      refreshConversation()
      if (response.qa_id) {
        // Use the authorized history after it has had a chance to load.
        void queryClient.fetchQuery({
          queryKey: [...historyKey, response.session_id],
          queryFn: () => askApi.getHistory(response.session_id),
          retry: false,
        }).catch(() => undefined).finally(() => {
          setCompleted(current => current === message ? null : current)
        })
      }
    } catch {
      if (isCurrent()) {
        setFailedRequest(request)
        refreshConversation()
        toast.error('Failed to get answer')
      }
    } finally {
      if (activeAsk.current === controller) {
        activeAsk.current = null
        setPending(null)
      }
    }
  }

  const messages: ChatMessage[] = [...(activeHistory || [])]
  if (completed && !messages.some(message => message.id === completed.id)) messages.push(completed)
  if (pending) messages.push({
    id: 'pending', question: pending.question, answer: pending.draft,
    citations: [], feedback: null, created_at: '', isLoading: true,
  })

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [activeHistory, completed, pending])

  const feedbackMutation = useMutation({
    mutationFn: ({ qaId, thumb }: { qaId: string; thumb: 'up' | 'down' }) =>
      feedbackApi.submit({ qa_id: qaId, thumb }),
    onSuccess: () => toast.success('Feedback saved'),
    onError: () => toast.error('Feedback unavailable'),
    onSettled: refreshConversation,
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!question.trim() || activeAsk.current) return
    void submitAsk({
      question,
      request_id: crypto.randomUUID(),
      session_id: currentSessionId || undefined,
      collection_id: currentCollectionId,
      top_k: 5, alpha: 0.7,
    })
    setQuestion('')
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSubmit(e) }
  }

  const verifyMessage = async (sessionId: string, messageId: string) => {
    const history = await askApi.getHistory(sessionId, 100)
    const verified = history.messages.find(item => item.id === messageId)
    if (!verified || useAuthStore.getState().user?.id !== userId) throw new Error('Message unavailable')
    return verified
  }

  const copyMessage = async (message: ChatMessage) => {
    if (!currentSessionId) return
    try {
      const verified = await verifyMessage(currentSessionId, message.id)
      await navigator.clipboard.writeText(verified.answer)
      toast.success('Copied')
    } catch {
      refreshConversation()
      toast.error('Message unavailable')
    }
  }

  const regenerateAnswer = async (msg: ChatMessage) => {
    if (!currentSessionId) return
    const sessionId = currentSessionId
    setRegeneratingId(msg.id)
    try {
      const verified = await verifyMessage(sessionId, msg.id)
      await askApi.ask({
        question: verified.question,
        session_id: sessionId,
        top_k: 5, alpha: 0.7,
      })
      toast.success('Regenerated')
    } catch { toast.error('Failed to regenerate') }
    finally {
      refreshConversation()
      setRegeneratingId(null)
    }
  }

  const exportSession = async (sessionId: string) => {
    try {
      const history = await askApi.getHistory(sessionId, 100)
      if (useAuthStore.getState().user?.id !== userId) return
      if (!history.messages.length) {
        refreshConversation()
        toast.error('No messages to export')
        return
      }
      const title = history.messages[0].question
      const scopeName = history.collection_id
        ? collectionsData?.collections.find(collection => collection.id === history.collection_id)?.name || 'Collection'
        : 'All Documents'
      const lines = [
        `# ${title}`, `Session: ${sessionId}`,
        `Collection: ${scopeName}`,
        `Exported: ${new Date().toLocaleString()}`, '', '---', '',
      ]
      history.messages.forEach((msg, idx) => {
        lines.push(`## Q${idx + 1}: ${msg.question}`, '', msg.answer, '')
        if (msg.citations.length > 0) {
          lines.push('**Sources:**')
          msg.citations.forEach(c => lines.push(`- ${c.document_name}${c.page_number ? ` (p.${c.page_number})` : ''}`))
          lines.push('')
        }
        lines.push('---', '')
      })
      const blob = new Blob([lines.join('\n')], { type: 'text/markdown' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `chat-${title.slice(0, 30).replace(/\s+/g, '-')}-${sessionId.slice(0, 8)}.md`
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success('Exported')
    } catch { refreshConversation(); toast.error('Export failed') }
  }

  return (
    <div className="flex h-full overflow-hidden">
      {/* ── Sessions sidebar ── */}
      <div className="w-56 flex-shrink-0 flex flex-col overflow-hidden"
        style={{ background: '#000', borderRight: '1px solid #1a1a1a' }}>

        {/* Collection picker */}
        <div className="p-2 flex-shrink-0" style={{ borderBottom: '1px solid #1a1a1a' }}>
          <div className="relative">
            <button
              onClick={() => setCollectionDropdownOpen(!collectionDropdownOpen)}
              className="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg text-xs transition-colors"
              style={{ background: '#0a0a0a', border: '1px solid #1a1a1a', color: '#888' }}
            >
              <FolderOpen size={12} className="flex-shrink-0" style={{ color: '#555' }} />
              <span className="flex-1 truncate text-left">{collectionLabel}</span>
              <ChevronDown size={11} style={{ color: '#555' }} />
            </button>
            {collectionDropdownOpen && (
              <div className="absolute top-full left-0 right-0 mt-1 rounded-lg py-1 z-10 animate-fade-in"
                style={{ background: '#0a0a0a', border: '1px solid #1a1a1a', boxShadow: '0 10px 30px rgba(0,0,0,0.8)' }}>
                <button
                  onClick={() => openChat(null, null)}
                  className="w-full text-left px-3 py-1.5 text-xs transition-colors"
                  style={{ color: !currentCollectionId ? '#fff' : '#888' }}
                  onMouseEnter={e => (e.currentTarget.style.background = '#111')}
                  onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                >
                  All Documents
                </button>
                {collectionsData?.collections.map(c => (
                  <button key={c.id}
                    onClick={() => openChat(null, c.id)}
                    className="w-full text-left px-3 py-1.5 text-xs transition-colors"
                    style={{ color: currentCollectionId === c.id ? '#fff' : '#888' }}
                    onMouseEnter={e => (e.currentTarget.style.background = '#111')}
                    onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                  >
                    <span className="block truncate">{c.name}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <button onClick={() => openChat(null, currentCollectionId)}
            className="btn btn-secondary w-full mt-2 py-2 text-xs">
            <Plus size={12} /> New chat
          </button>
        </div>

        {/* Session list */}
        <div className="flex-1 overflow-y-auto py-1">
          {sessions.map(session => (
            <div key={session.session_id} className="flex items-center gap-1 px-1.5 py-0.5">
              <button
                onClick={() => openChat(session.session_id, session.collection_id)}
                className="flex-1 text-left px-2 py-2 rounded-lg text-xs transition-colors min-w-0"
                style={{
                  background: currentSessionId === session.session_id ? '#111' : 'transparent',
                  color: currentSessionId === session.session_id ? '#fff' : '#555',
                }}
                onMouseEnter={e => { if (currentSessionId !== session.session_id) e.currentTarget.style.background = '#0a0a0a' }}
                onMouseLeave={e => { if (currentSessionId !== session.session_id) e.currentTarget.style.background = 'transparent' }}
              >
                <p className="truncate font-medium">{session.title}</p>
                <p className="mt-0.5" style={{ color: '#333', fontSize: 10 }}>
                  {new Date(session.last_activity).toLocaleDateString()}
                </p>
              </button>
              <button onClick={() => exportSession(session.session_id)}
                className="btn-ghost p-1.5 flex-shrink-0" title="Export">
                <Download size={11} />
              </button>
            </div>
          ))}
          {(!sessions.length) && (
            <p className="px-4 py-6 text-xs text-center" style={{ color: '#333' }}>No sessions yet</p>
          )}
        </div>
      </div>

      {/* ── Chat area ── */}
      <div className="flex-1 flex flex-col overflow-hidden" style={{ background: '#000' }}>
        {/* Collection banner */}
        {currentCollectionId && currentCollection && (
          <div className="flex items-center gap-2 px-5 py-2 flex-shrink-0"
            style={{ background: '#0a0a0a', borderBottom: '1px solid #1a1a1a' }}>
            <FolderOpen size={12} style={{ color: '#555' }} />
            <span className="text-xs" style={{ color: '#555' }}>
              Searching in <span style={{ color: '#888' }}>{currentCollection.name}</span>
            </span>
          </div>
        )}

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-5 py-6 space-y-6">
          {messages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center animate-fade-up">
              <div className="w-12 h-12 rounded-2xl flex items-center justify-center mb-5"
                style={{ background: '#0a0a0a', border: '1px solid #1a1a1a' }}>
                <FileText size={20} style={{ color: '#555' }} />
              </div>
              <h3 className="text-base font-semibold mb-2" style={{ color: '#fff' }}>
                Ask InsightForge
              </h3>
              <p className="text-sm max-w-xs" style={{ color: '#555' }}>
                {currentSessionId && historyQuery.isError
                  ? 'Conversation unavailable.'
                  : currentCollectionId ? `Searching in "${collectionLabel}"` : 'Ask anything about your documents.'}
              </p>
            </div>
          ) : (
            messages.map((message) => (
              <div key={message.id} className="space-y-3 animate-fade-in">
                {/* User */}
                <div className="flex justify-end">
                  <div className="bubble-user max-w-xl">{message.question}</div>
                </div>

                {/* Assistant */}
                <div className="flex justify-start">
                  <div className="bubble-assistant max-w-2xl w-full">
                    {message.isLoading ? (
                      <div className="flex items-center gap-2" style={{ color: '#555' }}>
                        <Loader2 size={13} className="animate-spin" />
                        <div>
                          <span className="text-xs">{message.answer ? 'Draft' : 'Searching...'}</span>
                          {message.answer && <p className="whitespace-pre-wrap">{message.answer}</p>}
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="markdown-content">
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>
                            {DOMPurify.sanitize(message.answer)}
                          </ReactMarkdown>
                        </div>

                        {/* Citations */}
                        {message.citations.length > 0 && (
                          <div className="mt-3 pt-3" style={{ borderTop: '1px solid #1a1a1a' }}>
                            <p className="text-xs mb-2" style={{ color: '#333' }}>Sources</p>
                            <div className="flex flex-wrap gap-1.5">
                              {message.citations.map((citation, idx) => (
                                <button key={idx} onClick={() => {
                                  setCitationSelection({ messageId: message.id, index: idx })
                                  void historyQuery.refetch()
                                }}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs transition-colors"
                                  style={{ background: '#111', border: '1px solid #1a1a1a', color: '#888' }}
                                  onMouseEnter={e => { e.currentTarget.style.background = '#1a1a1a'; e.currentTarget.style.color = '#fff' }}
                                  onMouseLeave={e => { e.currentTarget.style.background = '#111'; e.currentTarget.style.color = '#888' }}
                                >
                                  <FileText size={10} />
                                  {citation.source_id != null && `Source ${citation.source_id} · `}
                                  {citation.document_name}
                                  <ChevronRight size={10} />
                                </button>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* Actions */}
                        {!message.id.startsWith('refusal-') && <div className="mt-3 flex items-center gap-1" style={{ borderTop: '1px solid #1a1a1a', paddingTop: 10 }}>
                          <button onClick={() => copyMessage(message)} className="btn-ghost py-1 px-2 text-xs gap-1.5" title="Copy">
                            <Copy size={12} />
                          </button>
                          <button onClick={() => regenerateAnswer(message)} disabled={regeneratingId === message.id}
                            className="btn-ghost py-1 px-2 text-xs" title="Regenerate">
                            <RefreshCw size={12} className={regeneratingId === message.id ? 'animate-spin' : ''} />
                          </button>
                          <div className="flex items-center gap-0.5 ml-1">
                            <button
                              aria-label="Helpful"
                              onClick={() => feedbackMutation.mutate({ qaId: message.id, thumb: 'up' })}
                              disabled={message.feedback !== null}
                              className="btn-ghost py-1 px-2"
                              style={{ color: message.feedback === 'up' ? '#4ade80' : '#555' }}
                            >
                              <ThumbsUp size={12} />
                            </button>
                            <button
                              aria-label="Not helpful"
                              onClick={() => feedbackMutation.mutate({ qaId: message.id, thumb: 'down' })}
                              disabled={message.feedback !== null}
                              className="btn-ghost py-1 px-2"
                              style={{ color: message.feedback === 'down' ? '#f87171' : '#555' }}
                            >
                              <ThumbsDown size={12} />
                            </button>
                          </div>
                        </div>}
                      </>
                    )}
                  </div>
                </div>
              </div>
            ))
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* Input */}
        <div className="flex-shrink-0 px-5 pb-5 pt-3" style={{ borderTop: '1px solid #1a1a1a' }}>
          <form onSubmit={handleSubmit}
            className="flex items-end gap-3 rounded-xl p-3"
            style={{ background: '#0a0a0a', border: '1px solid #1a1a1a' }}>
            <textarea
              ref={inputRef}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={currentCollectionId ? `Ask about "${collectionLabel}"…` : 'Ask a question…'}
              rows={1}
              style={{
                background: 'transparent', border: 'none', outline: 'none',
                resize: 'none', flex: 1, color: '#fff', fontSize: 14,
                fontFamily: 'inherit', lineHeight: 1.5,
                maxHeight: 120, overflowY: 'auto',
              }}
              onInput={e => {
                const t = e.currentTarget
                t.style.height = 'auto'
                t.style.height = Math.min(t.scrollHeight, 120) + 'px'
              }}
            />
            {failedRequest && !pending && <button type="button" className="btn-ghost"
              onClick={() => void submitAsk(failedRequest)}>Retry answer</button>}
            {pending ? (
              <button type="button" className="btn-ghost" onClick={stopAsk}>Stop</button>
            ) : (
              <button type="submit" disabled={!question.trim()} aria-label="Send question"
                className="btn btn-primary flex-shrink-0 p-2.5 rounded-lg">
                <Send size={14} />
              </button>
            )}
          </form>
          <p className="text-center mt-2 text-xs" style={{ color: '#333' }}>
            Enter to send · Shift+Enter for new line
          </p>
        </div>
      </div>

      {/* ── Citation panel ── */}
      {selectedCitation && (
        <div className="w-72 flex-shrink-0 flex flex-col overflow-hidden animate-slide-in"
          style={{ background: '#000', borderLeft: '1px solid #1a1a1a' }}>
          <div className="flex items-center justify-between px-4 py-3 flex-shrink-0"
            style={{ borderBottom: '1px solid #1a1a1a' }}>
            <span className="text-xs font-medium" style={{ color: '#888' }}>
              Source {selectedCitation.source_id}
            </span>
            <button aria-label="Close source" onClick={() => setCitationSelection(null)} className="btn-ghost p-1">
              <X size={13} />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            <div>
              <p className="text-xs mb-1" style={{ color: '#555' }}>Document</p>
              <p className="text-sm font-medium" style={{ color: '#fff' }}>{selectedCitation.document_name}</p>
            </div>
            {(selectedCitation.page_number != null || selectedCitation.paragraph_number != null) && (
              <div>
                <p className="text-xs mb-1" style={{ color: '#555' }}>Indexed location</p>
                <p className="text-sm font-mono" style={{ color: '#888' }}>
                  {[
                    selectedCitation.page_number != null && `Page ${selectedCitation.page_number}`,
                    selectedCitation.paragraph_number != null && `Paragraph ${selectedCitation.paragraph_number}`,
                  ].filter(Boolean).join(' · ')}
                </p>
              </div>
            )}
            <div>
              <p className="text-xs mb-1.5" style={{ color: '#555' }}>Excerpt</p>
              <p className="text-xs leading-relaxed p-3 rounded-lg whitespace-pre-wrap break-words" style={{
                background: '#0a0a0a', border: '1px solid #1a1a1a', color: '#888',
              }}>
                {quote && quoteStart >= 0 ? (
                  <>
                    {passage.slice(0, quoteStart)}
                    <mark className="bg-amber-200 text-black">{quote}</mark>
                    {passage.slice(quoteStart + quote.length)}
                  </>
                ) : passage}
              </p>
            </div>
          </div>
        </div>
      )}

      {collectionDropdownOpen && (
        <div className="fixed inset-0 z-0" onClick={() => setCollectionDropdownOpen(false)} />
      )}
    </div>
  )
}
