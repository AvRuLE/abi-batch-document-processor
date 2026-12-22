# Repository instructions

- Keep the async Python API under `src/abi_batch_document_processor/` and the independently installable React app under `ui/`.
- Use `uv run --locked` for Python tooling and `npm ci --prefix ui` for a clean frontend install. Update the relevant lockfile when changing dependencies.
- For local startup, configuration, or health checks, see [the scaffold development skill](.agents/skills/scaffold-development/SKILL.md) and [the development guide](docs/development.md).
- For production FastAPI development and review, use [the fastapi-production skill](.agents/skills/fastapi-production/SKILL.md).
- Run the checks relevant to your changes. See [the testing guide](docs/testing.md) for unit, PostgreSQL integration, and browser checks.
- Use example environment files for placeholders. Keep real credentials and local environment files out of Git.
