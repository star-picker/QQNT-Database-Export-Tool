# Contributing to ARK-1

[简体中文](CONTRIBUTING.md) | **English**

Thanks for contributing to ARK-1. This document covers the development workflow, commit conventions and review expectations.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Before You Start](#before-you-start)
- [Development Setup](#development-setup)
- [Branch Model](#branch-model)
- [Commit Convention](#commit-convention)
- [Code Style](#code-style)
- [Testing](#testing)
- [Pull Request Process](#pull-request-process)
- [Release Process](#release-process)
- [License](#license)

## Code of Conduct

By participating you agree to follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Before You Start

- Search existing issues before opening a new one.
- Discuss larger features or refactors in an issue first.
- Report security issues privately per [SECURITY.en.md](SECURITY.en.md), never in a public issue.
- Never upload real databases, keys, tokens or identifiable screenshots.

## Development Setup

Requires Python 3.10+.

```bash
git clone https://github.com/star-picker/QQNT-Database-Export-Tool.git
cd QQNT-Database-Export-Tool

python -m venv .venv
# Windows: .venv\\Scripts\\activate
# macOS / Linux: source .venv/bin/activate

pip install -r requirements.txt
pip install pytest pyinstaller
```

Run:

```bash
python server.py --no-browser
```

## Branch Model

| Branch | Purpose |
|---|---|
| `main` | Stable release branch; reviewed PRs only |
| `release/x.y` | Maintenance branch (e.g. `release/1.1`); fixes only |
| `feat/<topic>` | New features |
| `fix/<topic>` | Bug fixes |
| `docs/<topic>` | Documentation |
| `chore/<topic>` | Build, dependencies, tooling |

Use lowercase English and hyphens, e.g. `feat/fts-search-ui`.

## Commit Convention

This project uses [Conventional Commits 1.0.0](https://www.conventionalcommits.org/).

```text
<type>(<scope>): <subject>

<body>

<footer>
```

### Types

| Type | Purpose |
|---|---|
| `feat` | New feature |
| `fix` | Bug fix |
| `perf` | Performance |
| `refactor` | Behavior-preserving refactor |
| `docs` | Documentation |
| `test` | Tests |
| `build` | Build/packaging |
| `ci` | CI configuration |
| `chore` | Maintenance |
| `revert` | Revert |

### Scopes

Common scopes: `fts`, `db-editor`, `remote`, `vision`, `export`, `cli`, `web`, `config`, `build`, `docs`.

### Examples

```text
feat(fts): add group message search to the web console

fix(remote): reject requests without a valid token

docs(readme): document the LAN mode and token flow

chore(release): prepare v1.1.0
```

### Breaking Changes

Add `!` after the type/scope and a `BREAKING CHANGE:` footer:

```text
feat(api)!: rename get_state to system_info

BREAKING CHANGE: clients must use the new command name.
```

## Code Style

- Python: 4 spaces, PEP 8; keep the existing single-file organization.
- HTML/JS/CSS: 2 spaces, UTF-8, LF (`.gitattributes` forces CRLF for `.bat`).
- User-facing text is Chinese; keep logs and exceptions searchable.
- Never commit databases, keys, exports, logs or build artifacts.
- Large binaries must include their source and license.

## Testing

Before releasing, run:

```bash
python -m compileall -q server.py tests
pytest -q
```

For database/FTS/export changes, add offline tests or document manual verification. Do not depend on real chat data.

## Pull Request Process

1. Fork the repository and branch from `main`.
2. Follow the commit convention above.
3. Fill in the PR template and link the issue (e.g. `Closes #2`).
4. Ensure CI passes with no new warnings.
5. A maintainer reviews the PR; merges are squash merges and the PR title must follow Conventional Commits.
6. The maintainer updates `CHANGELOG.md` and the version after merge.

## Release Process

Maintainers only:

1. Update `CHANGELOG.md` and the versions in `pyproject.toml` / `server.py`.
2. Commit `chore(release): prepare vX.Y.Z`.
3. Create an annotated tag: `git tag -a vX.Y.Z -m "vX.Y.Z"`.
4. Push the tag; GitHub Actions builds the Windows artifact and creates the release.
5. Verify the release assets and checksums.

## License

This project is licensed under [AGPL-3.0](LICENSE). By submitting a PR you agree to license your contribution under the same terms and confirm you have the right to submit the code and assets.
