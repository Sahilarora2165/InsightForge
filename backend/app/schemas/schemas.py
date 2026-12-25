"""
Pydantic Schemas for Request/Response Validation
"""
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

# ====================
# Enums
# ====================

class UserRoleEnum(StrEnum):
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class DocumentStatusEnum(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class FeedbackTypeEnum(StrEnum):
    UP = "up"
    DOWN = "down"


class CollectionMemberRoleEnum(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


# ====================
# Auth Schemas
# ====================

class UserRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    name: str = Field(..., min_length=1, max_length=255)


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: UserRoleEnum
    is_active: bool
    created_at: datetime
    last_login: datetime | None = None

    class Config:
        from_attributes = True


class UserUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    role: UserRoleEnum | None = None
    is_active: bool | None = None


# ====================
# Collection Schemas
# ====================

class CollectionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(None, max_length=1000)


class CollectionUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=1000)


class CollectionMemberResponse(BaseModel):
    membership_id: str
    user_id: str
    user_name: str
    user_email: str
    role: CollectionMemberRoleEnum
    added_at: datetime


class CollectionResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    created_by: str
    is_default: bool
    created_at: datetime
    updated_at: datetime
    document_count: int | None = None
    member_count: int | None = None

    class Config:
        from_attributes = True


class CollectionListResponse(BaseModel):
    collections: list[CollectionResponse]
    total: int


class AddMemberRequest(BaseModel):
    user_id: str
    role: CollectionMemberRoleEnum = CollectionMemberRoleEnum.VIEWER

    @field_validator('role')
    @classmethod
    def role_cannot_be_owner(cls, v):
        if v == CollectionMemberRoleEnum.OWNER:
            raise ValueError('Cannot assign owner role via this endpoint')
        return v


# ====================
# Document Schemas
# ====================

class DocumentResponse(BaseModel):
    id: str
    filename: str
    original_filename: str
    file_type: str
    file_size: int
    status: DocumentStatusEnum
    error_message: str | None = None
    page_count: int | None = None
    chunk_count: int
    uploaded_by: str
    collection_id: str | None = None
    created_at: datetime
    processed_at: datetime | None = None

    class Config:
        from_attributes = True


class DocumentListResponse(BaseModel):
    documents: list[DocumentResponse]
    total: int
    page: int
    per_page: int
    pages: int


class DocumentUploadResponse(BaseModel):
    id: str
    filename: str
    status: DocumentStatusEnum
    message: str
    collection_id: str | None = None


# ====================
# Ask (RAG) Schemas
# ====================

class Citation(BaseModel):
    document_id: str
    document_name: str
    page_number: int | None = None
    paragraph_number: int | None = None
    text_snippet: str
    relevance_score: float
    source_id: int | None = None
    chunk_id: str | None = None
    passage: str | None = None
    quote: str | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    request_id: UUID | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    alpha: float = Field(default=0.7, ge=0.0, le=1.0)
    session_id: str | None = None
    # Scope the search to a specific collection.
    # If None, search across all documents the user has access to.
    collection_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    session_id: str
    qa_id: str
    latency_ms: int
    model_name: str
    collection_id: str | None = None


class StreamAskResponse(BaseModel):
    chunk: str
    is_complete: bool
    citations: list[Citation] | None = None
    session_id: str | None = None
    qa_id: str | None = None


# ====================
# Feedback Schemas
# ====================

class FeedbackRequest(BaseModel):
    qa_id: str
    thumb: FeedbackTypeEnum
    comment: str | None = Field(None, max_length=1000)


class FeedbackResponse(BaseModel):
    success: bool
    message: str


# ====================
# Admin Schemas
# ====================

class StatsResponse(BaseModel):
    total_users: int
    total_documents: int
    total_chunks: int
    total_questions: int
    total_feedback: int
    feedback_positive: int
    feedback_negative: int
    documents_by_status: dict[str, int]
    questions_today: int
    questions_this_week: int


class UserListResponse(BaseModel):
    users: list[UserResponse]
    total: int
    page: int
    per_page: int
    pages: int


# ====================
# Chat History Schemas
# ====================

class ChatMessage(BaseModel):
    id: str
    question: str
    answer: str
    citations: list[Citation]
    feedback: FeedbackTypeEnum | None = None
    collection_id: str | None = None
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    messages: list[ChatMessage]
    session_id: str
    total: int


# ====================
# Health Check Schemas
# ====================

class HealthCheckResponse(BaseModel):
    status: str
    service: str


class ReadinessCheckResponse(BaseModel):
    ready: bool
    checks: dict[str, bool]


# ====================
# Error Schemas
# ====================

class ErrorResponse(BaseModel):
    error: str
    message: str
    details: dict[str, Any] | None = None
