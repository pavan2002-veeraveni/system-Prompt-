# System Prompt Workbench Documentation

Welcome to the documentation for **System Prompt Workbench (Topic 5)** — a full-stack application for authoring immutable versioned system prompts (`.md`), running deterministic 20-case adherence and 5-case override evaluation suites, executing same-suite A/B comparisons, and enforcing a configurable CI regression gate (default `90%`).

## Documentation Index

| Document | Purpose |
| --- | --- |
| [codebase.md](./codebase.md) | Repository layout, every backend/frontend module, database migration, Docker, and CI/CD file responsibilities. |
| [system-design.md](./system-design.md) | Architecture diagrams, ER schema, evaluation sequence, snapshot hashing, runtime safeguards, security/privacy model, and design trade-offs. |
| [implementation.md](./implementation.md) | Deep-dive into how prompt versioning, `.md` import/export, validators, model providers, evaluation engine, CLI gate, and React UI are implemented. |
| [api-reference.md](./api-reference.md) | Complete REST API contract for all endpoints under `/api/v1` with schemas, status codes, errors, and `curl` examples. |
| [testing.md](./testing.md) | Test strategy, complete test case catalog mapped to source modules, and commands to run tests locally and in CI. |
| [deployment-and-cicd.md](./deployment-and-cicd.md) | Multi-stage Dockerfiles, Nginx reverse proxy, Docker Compose (production & dev), single CI/CD GitHub Actions pipeline, env vars, and troubleshooting. |
| [walkthrough.md](./walkthrough.md) | 5-minute Topic 5 assessment walkthrough and evidence artifact index (`../evidence/`). |

## Quick Links

- Root overview & 5-minute walkthrough: [../README.md](../README.md)
- Environment template: [../.env.example](../.env.example)
- CI/CD pipeline: [../.github/workflows/ci.yml](../.github/workflows/ci.yml)
- Production Compose stack: [../docker-compose.yml](../docker-compose.yml)
- Development Compose override: [../docker-compose.dev.yml](../docker-compose.dev.yml)
