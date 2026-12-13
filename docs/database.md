# Database

Schema, tables and migrations.

[← Back to README](../README.md)

- [Database Schema & Migrations](#database-schema--migrations)
- [Database Migrations](#database-migrations)

## Database Schema & Migrations

The database is built on PostgreSQL and managed using SQLAlchemy models and Alembic.

```mermaid
erDiagram
    users ||--o{ jobs : "owns"
    users ||--o{ interviews : "conducts"
    users ||--o{ analysis_batches : "launches"
    users ||--o{ user_ai_provider_configs : "configures"
    users ||--o{ audit_logs : "actor"
    users ||--o{ system_error_logs : "user"

    jobs ||--|| application_forms : "has"
    jobs ||--o{ applications : "receives"

    candidate_accounts ||--o{ applications : "submits"

    applications ||--o{ application_responses : "contains"
    applications ||--o{ application_status_history : "tracks"
    applications ||--o{ interviews : "scheduled_for"
    applications ||--o{ ai_analysis_runs : "evaluated_in"

    users {
        int id PK
        string email UK
        string hashed_password
        string full_name
        string profile_image_url
        boolean is_active
        boolean is_superuser
        boolean is_email_verified
        string google_id UK
        datetime last_login_at
        datetime created_at
    }

    candidate_accounts {
        int id PK
        string email UK
        string hashed_password
        string full_name
        string profile_image_url
        boolean is_active
        boolean is_email_verified
        string google_id UK
        datetime created_at
    }

    jobs {
        int id PK
        uuid public_id UK
        int owner_id FK
        string company_name
        string position
        text description
        text required_skills
        text required_experience
        int leads_count
        datetime created_at
    }

    application_forms {
        int id PK
        int job_id FK,UK
        string public_token UK
        string title
        text description
        json fields
        boolean is_active
    }

    applications {
        int id PK
        int job_id FK
        int candidate_account_id FK
        string name
        string email
        string phone
        string resume_path
        string application_status
        string hiring_status
        string interview_status
        float ai_score
        json ai_analysis_details
        string analysis_status
        datetime candidate_at
        datetime submitted_at
    }

    application_responses {
        int id PK
        int application_id FK
        string field_id
        string field_label
        string field_type
        text value
        string file_path
    }

    interviews {
        int id PK
        int candidate_id FK
        int hr_id FK
        string interviewer
        datetime scheduled_at
        int duration_minutes
        string status
        string meeting_link
        text notes
    }

    analysis_batches {
        int id PK
        int owner_id FK
        int total
        int processed
        int successful_count
        int failed_count
        int skipped_count
        string status
        json application_ids
        int current_application_id
    }

    user_ai_provider_configs {
        int id PK
        int user_id FK,UK
        string provider
        string model_id
        string api_key_encrypted
        string base_url
        boolean is_active
    }

    audit_logs {
        int id PK
        int actor_user_id FK
        string action
        string resource_type
        int resource_id
        json details
        string ip_address
        string user_agent
        string request_id
        datetime created_at
    }
```

### Additional Relational & Support Tables
- `pending_registrations`: Stores unconfirmed user accounts during the 2-phase verification process (`email`, `hashed_password`, `full_name`, `token_hash`, `code_hash`, `expires_at`, `attempts`).
- `email_verifications`: Tracks verification attempt counters and cooldown windows.
- `application_status_history`: Historical log of candidate pipeline status transitions.
- `ai_analysis_runs`: Detailed logs of AI provider invocations (`latency_ms`, `error_type`, `error_message`, `status`).
- `system_error_logs`: 5xx server exceptions recorded with request IDs and user associations.
- `platform_settings`: Key-value runtime platform configuration (e.g. `registration_enabled`).
- `revoked_tokens`: JTI blacklist tracking revoked access tokens upon logout or role change.
- `session_cutoffs`: Tracks user password reset timestamps to invalidate all previously issued tokens.
- `contact_messages`: Inquiries submitted via the public landing page contact form.

---

## Database Migrations

Database migrations are managed using Alembic inside `backend/`.

### Automatic Startup Migrations
By default, `DB_AUTO_MIGRATE=true` is enabled in `backend/.env`. When the FastAPI server starts, it acquires a PostgreSQL advisory lock, checks the schema version against the Alembic head, and applies all pending migrations automatically.

### Manual Migration Commands
If you prefer to run migrations manually:

```bash
cd backend
source env/bin/activate

# Bring the database to the latest revision (also builds an empty database,
# which a bare `alembic upgrade head` cannot: the chain predates Alembic)
python -m app.core.migrations

# Apply pending migrations to an existing, versioned database
alembic upgrade head

# Roll back the most recent migration
alembic downgrade -1

# Inspect current database revision
alembic current

# Generate a new auto-detected migration after model changes
alembic revision --autogenerate -m "describe_schema_changes"
```
