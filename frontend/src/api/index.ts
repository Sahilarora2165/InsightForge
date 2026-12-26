import api from './client'
import { AskStreamError, readAskStream } from './askStream'
import { useAuthStore } from '../store/authStore'
import type {
  AuthResponse,
  User,
  Document,
  DocumentListResponse,
  DocumentUploadResponse,
  AskRequest,
  AskResponse,
  ChatSession,
  ChatHistoryResponse,
  FeedbackRequest,
  StatsResponse,
  UserListResponse,
  Collection,
  CollectionListResponse,
  CollectionMember,
} from '../types'

// ====================
// Auth API
// ====================

export const authApi = {
  login: async (email: string, password: string): Promise<AuthResponse> => {
    const response = await api.post('/api/auth/login', { email, password })
    return response.data
  },

  register: async (email: string, password: string, name: string): Promise<AuthResponse> => {
    const response = await api.post('/api/auth/register', { email, password, name })
    return response.data
  },

  refresh: async (): Promise<AuthResponse> => {
    const response = await api.post('/api/auth/refresh')
    return response.data
  },

  logout: async (): Promise<void> => {
    await api.post('/api/auth/logout')
  },

  getMe: async (): Promise<User> => {
    const response = await api.get('/api/auth/me')
    return response.data
  },

  updateMe: async (data: { name?: string }): Promise<User> => {
    const response = await api.put('/api/auth/me', data)
    return response.data
  },

  changePassword: async (oldPassword: string, newPassword: string): Promise<void> => {
    await api.post('/api/auth/change-password', {
      old_password: oldPassword,
      new_password: newPassword,
    })
  },
}

// ====================
// Collections API
// ====================

export const collectionsApi = {
  list: async (): Promise<CollectionListResponse> => {
    const response = await api.get('/api/collections')
    return response.data
  },

  get: async (id: string): Promise<Collection> => {
    const response = await api.get(`/api/collections/${id}`)
    return response.data
  },

  create: async (data: { name: string; description?: string }): Promise<Collection> => {
    const response = await api.post('/api/collections', data)
    return response.data
  },

  update: async (id: string, data: { name?: string; description?: string }): Promise<Collection> => {
    const response = await api.patch(`/api/collections/${id}`, data)
    return response.data
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/api/collections/${id}`)
  },

  getMembers: async (id: string): Promise<{ members: CollectionMember[]; total: number }> => {
    const response = await api.get(`/api/collections/${id}/members`)
    return response.data
  },

  addMember: async (
    collectionId: string,
    data: { user_id: string; role: 'editor' | 'viewer' }
  ): Promise<CollectionMember> => {
    const response = await api.post(`/api/collections/${collectionId}/members`, data)
    return response.data
  },

  removeMember: async (collectionId: string, membershipId: string): Promise<void> => {
    await api.delete(`/api/collections/${collectionId}/members/${membershipId}`)
  },

  getDocuments: async (
    collectionId: string,
    page = 1,
    perPage = 20
  ): Promise<DocumentListResponse> => {
    const params = new URLSearchParams({ page: String(page), per_page: String(perPage) })
    const response = await api.get(`/api/collections/${collectionId}/documents?${params}`)
    return response.data
  },
  
}

// ====================
// Documents API
// ====================

export const documentsApi = {
  list: async (page = 1, perPage = 20, status?: string, collectionId?: string): Promise<DocumentListResponse> => {
    const params = new URLSearchParams({ page: String(page), per_page: String(perPage) })
    if (status) params.append('status', status)
    if (collectionId) params.append('collection_id', collectionId)
    const response = await api.get(`/api/documents?${params}`)
    return response.data
  },

  get: async (id: string, signal?: AbortSignal): Promise<Document> => {
    const response = await api.get(`/api/documents/${id}`, { signal, timeout: 8000 })
    return response.data
  },

  upload: async (
    file: File,
    collectionId?: string | null,
    onProgress?: (progress: number) => void
  ): Promise<DocumentUploadResponse> => {
    const formData = new FormData()
    formData.append('file', file)
    if (collectionId) {
      formData.append('collection_id', collectionId)
    }

    const response = await api.post('/api/documents', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (progressEvent) => {
        if (onProgress && progressEvent.total) {
          const progress = Math.round((progressEvent.loaded * 100) / progressEvent.total)
          onProgress(progress)
        }
      },
    })
    return response.data
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/api/documents/${id}`)
  },

  download: async (id: string): Promise<Blob> => {
    const response = await api.get(`/api/documents/${id}/download`, { responseType: 'blob' })
    return response.data
  },

  reprocess: async (id: string): Promise<DocumentUploadResponse> => {
    const response = await api.post(`/api/documents/${id}/reprocess`)
    return response.data
  },
}

// ====================
// Ask API
// ====================

export const HISTORY_REFRESH_MS = 10_000

export const askApi = {
  ask: async (request: AskRequest): Promise<AskResponse> => {
    const response = await api.post('/api/ask', request)
    return response.data
  },

  stream: async (
    request: AskRequest, signal: AbortSignal, onProgress: (label: string) => void,
    onFallback: () => void,
  ): Promise<AskResponse> => {
    try {
      const token = useAuthStore.getState().accessToken
      const response = await fetch(api.getUri({ url: '/api/ask/stream' }), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(request),
        signal,
      })
      if (response.ok && response.body
        && response.headers.get('Content-Type')?.split(';')[0] === 'text/event-stream') {
        return await readAskStream(response.body, signal, onProgress)
      }
      void response.body?.cancel().catch(() => undefined)
      // The JSON client can refresh credentials and handle routes without SSE support.
      if (!response.ok && ![401, 405, 501, 502, 503, 504].includes(response.status)) {
        throw new AskStreamError('Could not start the answer stream')
      }
    } catch (error) {
      if (error instanceof AskStreamError) throw error
    }
    signal.throwIfAborted()
    onFallback()
    const response = await api.post<AskResponse>('/api/ask', request, { signal })
    return response.data
  },

  getHistory: async (
    sessionId?: string,
    limit = 50
  ): Promise<ChatHistoryResponse> => {
    const params = new URLSearchParams({ limit: String(limit) })
    if (sessionId) params.append('session_id', sessionId)
    const response = await api.get(`/api/history?${params}`)
    return response.data
  },

  getSessions: async (): Promise<{ sessions: ChatSession[] }> => {
    const response = await api.get('/api/sessions')
    return response.data
  },
}

// ====================
// Feedback API
// ====================

export const feedbackApi = {
  submit: async (request: FeedbackRequest): Promise<void> => {
    await api.post('/api/feedback', request)
  },

  get: async (qaId: string): Promise<{ feedback: 'up' | 'down' | null; comment: string | null }> => {
    const response = await api.get(`/api/feedback/${qaId}`)
    return response.data
  },

  delete: async (qaId: string): Promise<void> => {
    await api.delete(`/api/feedback/${qaId}`)
  },
}

// ====================
// Admin API
// ====================

export const adminApi = {
  getStats: async (): Promise<StatsResponse> => {
    const response = await api.get('/api/admin/stats')
    return response.data
  },

  getUsers: async (page = 1, perPage = 20): Promise<UserListResponse> => {
    const params = new URLSearchParams({ page: String(page), per_page: String(perPage) })
    const response = await api.get(`/api/admin/users?${params}`)
    return response.data
  },

  getUser: async (id: string): Promise<User> => {
    const response = await api.get(`/api/admin/users/${id}`)
    return response.data
  },

  createUser: async (data: {
    email: string
    password: string
    name: string
    role: string
  }): Promise<User> => {
    const response = await api.post('/api/admin/users', data)
    return response.data
  },

  updateUser: async (
    id: string,
    data: { name?: string; role?: string; is_active?: boolean }
  ): Promise<User> => {
    const response = await api.put(`/api/admin/users/${id}`, data)
    return response.data
  },

  deleteUser: async (id: string): Promise<void> => {
    await api.delete(`/api/admin/users/${id}`)
  },

  getAuditLogs: async (
    page = 1,
    perPage = 50
  ): Promise<{ logs: unknown[]; total: number }> => {
    const params = new URLSearchParams({ page: String(page), per_page: String(perPage) })
    const response = await api.get(`/api/admin/audit-logs?${params}`)
    return response.data
  },

  getAllFeedback: async (
    page = 1,
    perPage = 50,
    type?: string
  ): Promise<{ feedback: unknown[]; total: number }> => {
    const params = new URLSearchParams({ page: String(page), per_page: String(perPage) })
    if (type) params.append('type', type)
    const response = await api.get(`/api/admin/feedback?${params}`)
    return response.data
  },

  // Add to adminApi object:
  getPerformanceStats: async (): Promise<any> => {
    const response = await api.get('/api/admin/performance')
    return response.data
  },
}