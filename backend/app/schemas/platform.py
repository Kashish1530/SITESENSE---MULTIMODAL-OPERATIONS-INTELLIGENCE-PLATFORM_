from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class PlatformCompanyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    code: str = Field(..., min_length=1, max_length=50)
    industry: str = Field(default="warehouse", max_length=100)
    contact_person: Optional[str] = Field(default=None, max_length=255)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    address: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = True


class PlatformCompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    industry: Optional[str] = Field(default=None, max_length=100)
    contact_person: Optional[str] = Field(default=None, max_length=255)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    address: Optional[str] = Field(default=None, max_length=500)
    is_active: Optional[bool] = None


class PlatformCompanyResponse(BaseModel):
    id: uuid.UUID
    name: str
    code: str
    industry: str
    contact_person: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    address: Optional[str] = None
    is_active: bool
    status: str
    created_date: str
    sites_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class PlatformAdminCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)


class PlatformAdminUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    is_active: Optional[bool] = None


class PlatformAdminResponse(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    role: str
    is_active: bool
    is_owner: bool = False


class PlatformCompanyRequestCreate(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=255)
    requester_name: str = Field(..., min_length=1, max_length=255)
    contact_email: EmailStr
    phone_number: Optional[str] = Field(default=None, max_length=50)
    message: str = Field(..., min_length=1, max_length=2000)


class PlatformCompanyRequestUpdate(BaseModel):
    status: Optional[str] = None
    internal_review_notes: Optional[str] = None
    last_information_request_date: Optional[str] = None
    reminder_history: Optional[List[Dict[str, Any]]] = None
    history: Optional[List[Dict[str, Any]]] = None


class PlatformCompanyRequestResponse(BaseModel):
    id: str
    company_name: str
    requester_name: str
    contact_email: str
    phone_number: Optional[str] = None
    message: str
    submitted_at: str
    status: str
    last_information_request_date: Optional[str] = None
    reminder_history: List[Dict[str, Any]] = []
    history: List[Dict[str, Any]] = []
    internal_review_notes: Optional[str] = None
