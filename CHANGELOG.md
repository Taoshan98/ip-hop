# Changelog

All notable changes to IP-HOP will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Future features will be listed here

## [1.0.3] - 2026-12-23

### Security
- Enforced real JWT signature and expiration validation (`get_current_user`) across all `providers`, `domains`, and `metrics` endpoints (fixes authentication bypass)
- Replaced unmaintained `python-jose` with `PyJWT` and removed unused `passlib` dependency
- Fixed `ACCESS_TOKEN_EXPIRE_MINUTES` integer parsing and aligned cookie expiry with JWT lifetime; added `COOKIE_SECURE` env flag
- Added per-IP login rate limiting (`429 Too Many Requests` after 10 failed attempts in 60s)
- Disabled OpenAPI/Swagger endpoints by default (`ENABLE_DOCS=true` to enable) and added `CORS_ORIGINS` env support
- Validated fetched WAN IPs with `ipaddress.IPv4Address.is_global` and validated provider `zone_id` / `record_id` / `domain_id` against path traversal
- Sanitized provider error messages to prevent leaking query-string tokens (e.g., DuckDNS) in logs or database history
- Upgraded `next` / `react` / `react-dom` to patch React2Shell (CVE-2025-55182 / CVE-2025-66478)
- Updated Docker base images to `alpine3.21`

## [1.0.0] - 2025-11-30

### Added
- Initial stable release of IP-HOP
- FastAPI backend with async architecture
- Next.js frontend with TypeScript
- Multi-provider DDNS support (Cloudflare, Dynu)
- Cron-based domain update scheduling
- Encrypted credential storage
- JWT authentication with HttpOnly cookies
- Comprehensive test suite (73 tests)
- Docker deployment with multi-stage builds
- GitHub Actions CI/CD pipeline
- Security scanning with Trivy
- Health check endpoints

### Security
- Mandatory ENCRYPTION_KEY for credential storage
- Non-root user in Docker containers
- HttpOnly cookie implementation
- Environment-based secrets management

### Infrastructure
- Alpine-based Docker images (~200MB)
- Multi-architecture support (amd64, arm64)
- GitHub Container Registry publishing
- Automated testing on PRs and main branch

---

## Version History

- **v1.0.0** (2025-11-30): Initial stable release
