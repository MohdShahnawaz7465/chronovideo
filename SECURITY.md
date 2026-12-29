# Security Policy

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities (such as path traversal, XSS, SSRF, secret exposure, or DoS bugs).

Instead, report them privately via GitHub Security Advisories on this repository (or contact the maintainer directly) with:
1. Affected endpoint or file
2. Steps to reproduce / minimal proof of concept
3. Impact assessment

## Built-in Security Safeguards

- Strict `ALLOWED_ORIGINS` CORS configuration (`allow_credentials` is disabled when wildcard `*` is used)
- Path-traversal containment checks on `GET /api/files/{file_name}`
- Streaming upload size cap (`MAX_UPLOAD_MB`, default `50` MB) and extension allowlist
- Security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`)
- In-memory sliding-window rate limiter (`RATE_LIMIT_PER_MINUTE`)
- API keys sent strictly via HTTPS headers (`x-goog-api-key`), never CLI arguments
- Automatic temp-file deletion after PDF export responses
