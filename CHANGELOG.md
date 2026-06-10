# Changelog

## 0.1.2

- Add `repomap scan` for local Git repository scanning.
- Add repository registry commands:
  - `repomap init`
  - `repomap config`
  - `repomap add`
  - `repomap list`
  - `repomap get`
  - `repomap remove`
  - `repomap update repo`
  - `repomap update set-path`
  - `repomap update unset-path`
  - `repomap refresh`
  - `repomap clone-missing`
  - `repomap sync`
- Add `repomap.config.json`, `repos.json`, and `repo-local-state.json` file support.

## 0.1.1

- Remove the `repo-local-mapper` compatibility command.
- Keep `repomap` as the only installed CLI command.

## 0.1.0

- Add `repomap` CLI.
- Support recursive local Git repository scanning.
- Support Git remote URL normalization.
- Support JSON output to stdout or `--output`.
- Support duplicate local path grouping by canonical Git URL.
- Add `--version`.
