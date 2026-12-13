# Troubleshooting

Common problems and their fixes.

[← Back to README](../README.md)

## Troubleshooting

### Database Connectivity Error (503 Service Unavailable)
- **Symptom**: Requests fail with HTTP 503 and `detail: "The service is temporarily unavailable"`.
- **Cause**: PostgreSQL is stopped, unreachable, or credentials in `DATABASE_URL` are incorrect.
- **Solution**: Ensure PostgreSQL is running (`sudo systemctl status postgresql`) and verify connection credentials using `psql <DATABASE_URL>`.

### AI Analysis Fails with "AI is not set up for your account" (400 Bad Request)
- **Symptom**: Triggering an AI analysis returns HTTP 400.
- **Cause**: `REQUIRE_USER_AI_CONFIG=true` is set, and the HR user has not yet configured their AI provider credentials.
- **Solution**: Navigate to **Settings -> AI Provider** in the CRM, choose an AI provider (e.g. OpenRouter, Groq, or Gemini), enter an API key, select a model, test the connection, and save.

### Email Verification Codes Not Received
- **Symptom**: Registering a new account does not send an email.
- **Cause**: `RESEND_API_KEY` is empty, or `EMAIL_FROM` is using the sandbox sender (`onboarding@resend.dev`) to send to an unverified recipient.
- **Solution**: In local development, check the backend console terminal output where verification codes and links are printed directly. In production, configure a verified Resend domain.

### Google Sign-In Fails or Displays Error Popup
- **Symptom**: Clicking "Sign in with Google" fails or displays an OAuth configuration error.
- **Cause**: `GOOGLE_CLIENT_ID` or redirect URIs are mismatched between `backend/.env`, `crm/.env.local`, and the Google Cloud Console.
- **Solution**: Ensure `VITE_GOOGLE_CLIENT_ID` in `crm/` matches `GOOGLE_CLIENT_ID` in `backend/`, and verify that `http://localhost:5173/oauth/callback` is added to "Authorized redirect URIs" in the Google Cloud Console.
