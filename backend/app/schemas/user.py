from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserBase(BaseModel):
    email: EmailStr
    full_name: str


class UserCreate(UserBase):
    password: str


class UserUpdate(BaseModel):
    full_name: str | None = None
    password: str | None = None


class AdminUserUpdate(BaseModel):
    # Superuser can edit a user's profile/status flags.
    # All fields optional.


    full_name: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None

    @field_validator("full_name")
    @classmethod
    def _trim_full_name(cls, value: str | None) -> str | None:
        """Reject blank names (the column is NOT NULL and shown everywhere)."""
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Full name cannot be empty")
        return value


class UserResponse(UserBase):
    id: int
    is_active: bool
    is_superuser: bool

    model_config = ConfigDict(from_attributes=True)


class UserProfileResponse(BaseModel):
    """The authenticated user's own profile, returned by the Settings endpoints.

    Deliberately smaller than the admin ``UserResponse``: it exposes only what
    the Settings page needs and never any password/security data. ``EmailStr``
    normalizes the address (lowercased) exactly like the auth endpoints.
    """

    id: int
    email: EmailStr
    full_name: str
    profile_image: str | None = None
    # Whether the account has a local password (false for Google-only
    # accounts, which cannot use the password-change flow). Mirrors the
    # existing ``ResetTokenInfo.has_password`` convention.
    has_password: bool
    #: False until the account confirms its email address. The frontend needs
    #: it to decide whether the panel can be used; the panel endpoints enforce
    #: it server-side regardless.
    is_email_verified: bool = True
    # The caller's own role, so the frontend can show/guard the admin panel.
    # Purely a UX hint: every admin endpoint re-checks it server-side.
    is_superuser: bool = False
    #: Workspaces this account may use, and the one this session is in.
    available_roles: list[str] = ["user"]
    active_role: str = "user"
    #: A new email waiting for the code mailed to it (see
    #: app.services.email_change); ``email`` changes only once it is confirmed.
    pending_email: str | None = None

    model_config = ConfigDict(from_attributes=True)


class EmailChangedResponse(UserProfileResponse):
    """The profile with its new email, and this device's new session (older ones ended)."""

    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"


class EmailChangeConfirm(BaseModel):
    """The 6-digit code mailed to the new address (HR and Candidate Portal)."""

    code: str = Field(pattern=r"^\s*\d{6}\s*$")


class UserProfileUpdate(BaseModel):
    """Editable subset of the authenticated user's own profile.

    Both fields are optional so a client can update just one of them.
    """

    full_name: str | None = None
    email: EmailStr | None = None
    #: Needed only with a new ``email`` (app.services.current_password).
    current_password: str | None = Field(default=None, max_length=72)

    @field_validator("full_name")
    @classmethod
    def _trim_and_require_full_name(cls, value: str | None) -> str | None:
        """Trim surrounding whitespace and reject empty names.

        ``Field(min_length=1)`` alone would accept a name made of spaces, so
        the value is stripped first and then required to be non-empty.
        """
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Full name cannot be empty")
        return value


class DeleteAccountRequest(BaseModel):
    """Payload for deleting one's own account (HR and candidate)."""

    current_password: str | None = Field(default=None, max_length=72)


class ChangePasswordRequest(BaseModel):
    """Payload for changing the authenticated user's own password.

    ``new_password`` mirrors the existing password rules (see
    ``app.core.security``): required, and at most 72 characters because bcrypt
    only hashes its first 72 bytes.
    """

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=1, max_length=72)
