# sdd-xreq-nexus

Local Git repository mapper.

## Usage

Install the CLI in editable mode:

```bash
python3 -m pip install -e .
```

Scan one or more local roots and output a JSON mapping from Git remotes to local
repository paths:

```bash
repomap scan ~/Projects ~/Work
```

Compact JSON:

```bash
repomap scan --compact ~/Projects
```

Write the scan result to a file:

```bash
repomap scan ~/Projects --output ./repo-mapping.json
```

Show the installed version:

```bash
repomap --version
```

Without installation, you can still run the module file directly:

```bash
python3 repo_local_mapper.py scan ~/Projects --output ./repo-mapping.json
```

You can also import it from Python:

```python
from repo_local_mapper import scan_roots

records = scan_roots(["~/Projects"])
```

## Registry Files

`repomap` can also manage a team repository registry.

```text
repomap.config.json      tool configuration, safe to commit
repos.json               team repository list, safe to commit
repo-local-state.json    machine-local path state, do not commit
tmp_projects/            default clone destination
```

Default `repomap.config.json`:

```json
{
  "registryFile": "./repos.json",
  "localStateFile": "./repo-local-state.json",
  "defaultCloneDir": "./tmp_projects",
  "output": {
    "format": "json",
    "pretty": true
  }
}
```

## Registry Commands

Initialize registry files:

```bash
repomap init
```

Print the effective configuration:

```bash
repomap config
```

Add repositories:

```bash
repomap add --name api --git-url git@github.com:org/api.git
repomap add --name api --git-url git@github.com:org/api.git --path ~/Projects/api
```

Query and remove repositories:

```bash
repomap list
repomap get api
repomap remove api
```

Update repository metadata or local path state:

```bash
repomap update repo api --git-url git@github.com:org/api.git --description "api service"
repomap update set-path api ~/Projects/api
repomap update unset-path api
```

Refresh local path state:

```bash
repomap refresh
```

Clone repositories without a valid local path:

```bash
repomap clone-missing
repomap clone-missing --clone-dir ~/Projects/team
```

Refresh and then clone missing repositories:

```bash
repomap sync
repomap sync --clone-dir ~/Projects/team
```

Override registry or local state file paths per command:

```bash
repomap list --registry-file ./team-repos.json
repomap refresh --local-state-file ./my-local-state.json
```

## Output Shape

```json
[
  {
    "repositoryName": "repo",
    "canonicalGitUrls": ["github.com/org/repo"],
    "gitUrls": [
      "git@github.com:org/repo.git",
      "https://github.com/org/repo"
    ],
    "localPaths": ["/Users/me/Projects/repo"],
    "remotes": [
      {
        "name": "origin",
        "url": "git@github.com:org/repo.git",
        "direction": "fetch",
        "canonicalUrl": "github.com/org/repo",
        "localPath": "/Users/me/Projects/repo"
      }
    ]
  }
]
```

## Behavior

- Recursively scans the roots you pass in.
- Detects regular Git worktrees by the presence of `.git`.
- Reads all remotes with `git remote -v`.
- Normalizes common remote URL forms, including SSH SCP-like URLs and HTTPS URLs.
- Groups multiple local paths when they point at the same canonical Git URL.
- Keeps the raw Git URLs and per-remote details instead of only storing the first
  remote.

## Versioning

The CLI uses semantic versions from `pyproject.toml`.

- Patch release: bug fixes, for example `0.1.1`.
- Minor release: backward-compatible features, for example `0.2.0`.
- Major release: breaking changes, for example `1.0.0`.

Release flow:

```bash
git add .
git commit -m "Release v0.1.0"
git tag v0.1.0
```

Record user-facing changes in `CHANGELOG.md` for each version.
