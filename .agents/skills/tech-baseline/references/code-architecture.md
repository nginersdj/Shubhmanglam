# Code architecture: decide, then write 01-code-architecture.md
Decide each:
- Repo layout and what may be shared between services (contracts and utilities, never domain logic)
- Style inside a service (layered, hexagonal, vertical slice) and allowed dependency direction
- Folder tree of one service, down to where a new feature's files go
- Layers: what each may and may not do (handler, use case, domain, repository, provider adapter)
- Dependency injection, configuration loading, typed models and validation at the edges
- Error model, result vs exception, mapping to API status
- Database access style, transactions, migrations
- Test layout, fakes for providers, contract tests
- Lint, format, naming, commit and review rules
The document must include the folder tree, a dependency diagram and one short example of a request passing through every layer. Rules should be checkable by a linter or test where possible.
