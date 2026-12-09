from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class PlatformCompanyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    code: str = Field(..., min_length=1, max_length=50)
    industry: str = Field(default="warehouse", max_length=100)
    contact_person: Optional[str] = Field(default=None, max_length=255)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    address: Optional[str] = Field(default=None, max_length=500)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    is_active: bool = True


class PlatformCompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    industry: Optional[str] = Field(default=None, max_length=100)
    contact_person: Optional[str] = Field(default=None, max_length=255)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    address: Optional[str] = Field(default=None, max_length=500)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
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
    name: Optional[str] = Field(default=None, max_length=200)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    gender: Optional[str] = Field(default=None, max_length=20)
    supervision: Optional[str] = Field(default=None, max_length=255)
    company_name: Optional[str] = Field(default=None, max_length=255)
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _validate_name(self) -> "PlatformAdminCreate":
        full = (
            self.name.strip()
            if self.name
            else f"{self.first_name or ''} {self.last_name or ''}".strip()
        )
        if not full:
            raise ValueError("Administrator name or first_name is required.")
        return self


class PlatformAdminUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    gender: Optional[str] = Field(default=None, max_length=20)
    supervision: Optional[str] = Field(default=None, max_length=255)
    company_name: Optional[str] = Field(default=None, max_length=255)
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)
    is_active: Optional[bool] = None


class PlatformAdminResponse(BaseModel):
    id: uuid.UUID
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    name: str
    email: str
    role: str
    gender: Optional[str] = None
    supervision: Optional[str] = None
    company_name: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    pincode: Optional[str] = None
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
