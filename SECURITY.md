# Security

- Never commit OAuth clients, refresh tokens, cookies, passwords or API keys.
- Use repository/environment secrets and least-privilege official scopes.
- Reports expose credential **presence only**, never values.
- External publishing and destructive actions default to off in `config/control-plane.json`.
- The dashboard binds to loopback by default; use a trusted proxy if exposed.
- Audit integrity is detectable, not an access-control replacement. Protect the host and database backups.
- Report a suspected leak by revoking the affected credential first, then rotate and inspect audit/workflow logs.
