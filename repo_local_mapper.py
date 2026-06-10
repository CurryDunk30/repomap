import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path
from urllib.parse import urlparse


PACKAGE_NAME = "sdd-xreq-nexus"
CLI_NAME = "repomap"
VERSION = "0.1.2"
DEFAULT_CONFIG_FILE = "./repomap.config.json"
DEFAULT_CONFIG = {
    "registryFile": "./repos.json",
    "localStateFile": "./repo-local-state.json",
    "defaultCloneDir": "./tmp_projects",
    "output": {"format": "json", "pretty": True},
}


def normalize_git_url(url: str) -> str:
    """Return a stable host/path key for common Git remote URL forms."""
    value = url.strip()
    if not value:
        return ""

    scp_like = re.match(r"^(?:(?P<user>[^@/:]+)@)?(?P<host>[^/:]+):(?P<path>.+)$", value)
    if scp_like and "://" not in value:
        host = scp_like.group("host")
        path = scp_like.group("path")
    else:
        parsed = urlparse(value)
        if parsed.scheme:
            host = parsed.hostname or parsed.netloc
            path = parsed.path.lstrip("/")
        else:
            parts = value.split("/", 1)
            host = parts[0]
            path = parts[1] if len(parts) == 2 else ""

    if path.endswith(".git"):
        path = path[:-4]
    return f"{host.lower()}/{path.strip('/')}"


def discover_git_repos(roots) -> list[Path]:
    """Recursively find non-bare Git working trees under the given roots."""
    discovered = []
    seen = set()
    for root in roots:
        root_path = Path(root).expanduser().resolve()
        if not root_path.exists():
            continue
        for current, dirs, _files in os.walk(root_path):
            current_path = Path(current)
            if _has_git_metadata(current_path):
                repo_path = _git_toplevel(current_path) or current_path.resolve()
                if repo_path not in seen:
                    seen.add(repo_path)
                    discovered.append(repo_path)
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", ".venv", "__pycache__"}]
    return sorted(discovered, key=lambda p: str(p))


def build_mapping(repo_paths) -> list[dict]:
    groups = {}
    for repo_path in repo_paths:
        path = Path(repo_path).expanduser().resolve()
        top = _git_toplevel(path) or path
        remotes = _read_remotes(top)
        canonical_urls = sorted({normalize_git_url(remote["url"]) for remote in remotes if remote["url"]})
        group_key = canonical_urls[0] if canonical_urls else f"local:{top}"
        group = groups.setdefault(
            group_key,
            {
                "repositoryName": _repo_name(canonical_urls, top),
                "canonicalGitUrls": set(),
                "gitUrls": set(),
                "localPaths": set(),
                "remotes": [],
            },
        )
        group["canonicalGitUrls"].update(canonical_urls)
        group["gitUrls"].update(remote["url"] for remote in remotes if remote["url"])
        group["localPaths"].add(str(top))
        group["remotes"].extend(_unique_remotes(remotes, str(top)))

    records = []
    for group in groups.values():
        records.append(
            {
                "repositoryName": group["repositoryName"],
                "canonicalGitUrls": sorted(group["canonicalGitUrls"]),
                "gitUrls": sorted(group["gitUrls"]),
                "localPaths": sorted(group["localPaths"]),
                "remotes": sorted(
                    group["remotes"],
                    key=lambda r: (r["localPath"], r["name"], r["direction"], r["url"]),
                ),
            }
        )
    return sorted(records, key=lambda r: (r["repositoryName"], r["localPaths"]))


def scan_roots(roots) -> list[dict]:
    return build_mapping(discover_git_repos(roots))


def load_config(config_file=DEFAULT_CONFIG_FILE) -> dict:
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    path = Path(config_file)
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        config.update({k: v for k, v in loaded.items() if k != "output"})
        config["output"].update(loaded.get("output", {}))
    return config


def init_registry_files(config_file=DEFAULT_CONFIG_FILE, config: dict | None = None) -> None:
    config_path = Path(config_file)
    if not config_path.exists():
        _write_json(config_path, DEFAULT_CONFIG)
    config = config or load_config(config_file)
    registry_path = Path(config["registryFile"])
    state_path = Path(config["localStateFile"])
    if not registry_path.exists():
        _write_json(registry_path, {"repositories": []})
    if not state_path.exists():
        _write_json(state_path, {"repositories": {}})
    Path(config["defaultCloneDir"]).mkdir(parents=True, exist_ok=True)


def _apply_storage_overrides(config: dict, args) -> None:
    if getattr(args, "registry_file", None):
        config["registryFile"] = args.registry_file
    if getattr(args, "local_state_file", None):
        config["localStateFile"] = args.local_state_file


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    storage_parent = argparse.ArgumentParser(add_help=False)
    storage_parent.add_argument("--registry-file")
    storage_parent.add_argument("--local-state-file")

    parser = argparse.ArgumentParser(
        prog=CLI_NAME,
        description="Scan local Git repositories and map Git remote URLs to local paths.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{CLI_NAME} {_version()}",
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG_FILE, help="Path to repomap config JSON.")
    subparsers = parser.add_subparsers(dest="command")

    scan_parser = subparsers.add_parser(
        "scan",
        help="scan local Git repositories",
        description="Scan local Git repositories and map Git remote URLs to local paths.",
    )
    scan_parser.add_argument("roots", nargs="+", help="Root directories to scan recursively.")
    scan_parser.add_argument("--compact", action="store_true", help="Print compact JSON.")
    scan_parser.add_argument("-o", "--output", help="Write JSON to this file instead of stdout.")

    subparsers.add_parser("init", parents=[storage_parent], help="initialize repomap registry files")
    subparsers.add_parser("config", parents=[storage_parent], help="print effective configuration")

    add_parser = subparsers.add_parser("add", parents=[storage_parent], help="add a repository to the registry")
    add_parser.add_argument("--name", required=True)
    add_parser.add_argument("--git-url", required=True)
    add_parser.add_argument("--description", default="")
    add_parser.add_argument("--path")

    subparsers.add_parser("list", parents=[storage_parent], help="list registered repositories")

    get_parser = subparsers.add_parser("get", parents=[storage_parent], help="get one registered repository")
    get_parser.add_argument("name")

    remove_parser = subparsers.add_parser("remove", parents=[storage_parent], help="remove one registered repository")
    remove_parser.add_argument("name")

    update_parser = subparsers.add_parser("update", parents=[storage_parent], help="update repository metadata or local path")
    update_subparsers = update_parser.add_subparsers(dest="update_command")
    update_repo_parser = update_subparsers.add_parser("repo")
    update_repo_parser.add_argument("name")
    update_repo_parser.add_argument("--git-url")
    update_repo_parser.add_argument("--description")
    update_set_path_parser = update_subparsers.add_parser("set-path")
    update_set_path_parser.add_argument("name")
    update_set_path_parser.add_argument("path")
    update_unset_path_parser = update_subparsers.add_parser("unset-path")
    update_unset_path_parser.add_argument("name")

    subparsers.add_parser("refresh", parents=[storage_parent], help="refresh local path state")

    clone_missing_parser = subparsers.add_parser("clone-missing", parents=[storage_parent], help="clone repositories without local paths")
    clone_missing_parser.add_argument("--clone-dir")

    sync_parser = subparsers.add_parser("sync", parents=[storage_parent], help="refresh local paths then clone missing repositories")
    sync_parser.add_argument("--clone-dir")

    args = parser.parse_args(argv)
    config = load_config(args.config)
    _apply_storage_overrides(config, args)

    if args.command == "init":
        init_registry_files(args.config, config)
        return 0
    if args.command == "config":
        _print_json(config)
        return 0
    if args.command == "add":
        return _cmd_add(args, config)
    if args.command == "list":
        _print_json(_load_registry(config)["repositories"])
        return 0
    if args.command == "get":
        _print_json(_require_repo(_load_registry(config), args.name))
        return 0
    if args.command == "remove":
        return _cmd_remove(args, config)
    if args.command == "update":
        return _cmd_update(args, config)
    if args.command == "refresh":
        return _cmd_refresh(config)
    if args.command == "clone-missing":
        return _cmd_clone_missing(args, config)
    if args.command == "sync":
        return _cmd_sync(args, config)
    if args.command != "scan":
        parser.error("the following arguments are required: command")

    indent = None if args.compact else 2
    payload = json.dumps(scan_roots(args.roots), ensure_ascii=False, indent=indent)
    if args.output:
        output_path = Path(args.output).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{payload}\n", encoding="utf-8")
    else:
        print(payload)
    return 0


def _cmd_add(args, config: dict) -> int:
    registry = _load_registry(config)
    state = _load_state(config)
    canonical = normalize_git_url(args.git_url)
    if _find_repo(registry, args.name) or _find_repo_by_canonical(registry, canonical):
        _fail(f"repository already exists: {args.name}")
    if args.path:
        local_path = _validate_local_path(args.path, canonical)
    repo = {
        "name": args.name,
        "gitUrl": args.git_url,
        "canonicalGitUrl": canonical,
        "description": args.description,
    }
    registry["repositories"].append(repo)
    registry["repositories"].sort(key=lambda r: r["name"])
    if args.path:
        state["repositories"][canonical] = {
            "localPath": str(local_path),
            "lastStatus": "ok",
            "lastMessage": "",
        }
    _save_registry(config, registry)
    _save_state(config, state)
    return 0


def _cmd_remove(args, config: dict) -> int:
    registry = _load_registry(config)
    state = _load_state(config)
    repo = _require_repo(registry, args.name)
    registry["repositories"] = [r for r in registry["repositories"] if r["name"] != args.name]
    state["repositories"].pop(repo["canonicalGitUrl"], None)
    _save_registry(config, registry)
    _save_state(config, state)
    return 0


def _cmd_update(args, config: dict) -> int:
    if args.update_command == "repo":
        return _cmd_update_repo(args, config)
    if args.update_command == "set-path":
        return _cmd_update_set_path(args, config)
    if args.update_command == "unset-path":
        return _cmd_update_unset_path(args, config)
    _fail("missing update command")


def _cmd_update_repo(args, config: dict) -> int:
    registry = _load_registry(config)
    state = _load_state(config)
    repo = _require_repo(registry, args.name)
    old_canonical = repo["canonicalGitUrl"]
    if args.git_url:
        new_canonical = normalize_git_url(args.git_url)
        duplicate = _find_repo_by_canonical(registry, new_canonical)
        if duplicate and duplicate["name"] != args.name:
            _fail(f"repository already exists for git URL: {args.git_url}")
        repo["gitUrl"] = args.git_url
        repo["canonicalGitUrl"] = new_canonical
        if old_canonical != new_canonical and old_canonical in state["repositories"]:
            state["repositories"][new_canonical] = state["repositories"].pop(old_canonical)
    if args.description is not None:
        repo["description"] = args.description
    _save_registry(config, registry)
    _save_state(config, state)
    return 0


def _cmd_update_set_path(args, config: dict) -> int:
    registry = _load_registry(config)
    state = _load_state(config)
    repo = _require_repo(registry, args.name)
    local_path = _validate_local_path(args.path, repo["canonicalGitUrl"])
    state["repositories"][repo["canonicalGitUrl"]] = {
        "localPath": str(local_path),
        "lastStatus": "ok",
        "lastMessage": "",
    }
    _save_state(config, state)
    return 0


def _cmd_update_unset_path(args, config: dict) -> int:
    registry = _load_registry(config)
    state = _load_state(config)
    repo = _require_repo(registry, args.name)
    state["repositories"].pop(repo["canonicalGitUrl"], None)
    _save_state(config, state)
    return 0


def _cmd_refresh(config: dict) -> int:
    result = refresh_state(config)
    _print_json(result)
    return 0


def refresh_state(config: dict) -> list[dict]:
    registry = _load_registry(config)
    state = _load_state(config)
    results = []
    for repo in registry["repositories"]:
        canonical = repo["canonicalGitUrl"]
        entry = state["repositories"].get(canonical)
        if not entry or not entry.get("localPath"):
            results.append({"name": repo["name"], "status": "missing"})
            continue
        ok, message = _local_path_matches(entry["localPath"], canonical)
        if ok:
            entry["lastStatus"] = "ok"
            entry["lastMessage"] = ""
            results.append({"name": repo["name"], "status": "ok", "localPath": str(Path(entry["localPath"]).expanduser().resolve())})
        else:
            state["repositories"].pop(canonical, None)
            results.append({"name": repo["name"], "status": "removed", "reason": message})
    _save_state(config, state)
    return results


def _cmd_clone_missing(args, config: dict) -> int:
    result = clone_missing(config, args.clone_dir)
    _print_json(result)
    return 0


def _cmd_sync(args, config: dict) -> int:
    refresh_result = refresh_state(config)
    clone_result = clone_missing(config, args.clone_dir)
    _print_json({"refresh": refresh_result, "cloneMissing": clone_result})
    return 0


def clone_missing(config: dict, clone_dir: str | None = None) -> list[dict]:
    registry = _load_registry(config)
    state = _load_state(config)
    base_dir = Path(clone_dir or config["defaultCloneDir"]).expanduser().resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for repo in registry["repositories"]:
        canonical = repo["canonicalGitUrl"]
        entry = state["repositories"].get(canonical)
        if entry and entry.get("localPath"):
            ok, _message = _local_path_matches(entry["localPath"], canonical)
            if ok:
                results.append({"name": repo["name"], "status": "skipped", "localPath": str(Path(entry["localPath"]).expanduser().resolve())})
                continue
            state["repositories"].pop(canonical, None)
        target = base_dir / repo["name"]
        if target.exists():
            results.append(
                {
                    "name": repo["name"],
                    "status": "failed",
                    "reason": f"destination already exists: {target}",
                    "hint": "Choose a different --clone-dir or remove the existing destination.",
                }
            )
            continue
        completed = subprocess.run(
            ["git", "clone", repo["gitUrl"], str(target)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if completed.returncode == 0:
            local_path = target.resolve()
            state["repositories"][canonical] = {
                "localPath": str(local_path),
                "lastStatus": "ok",
                "lastMessage": "",
            }
            results.append({"name": repo["name"], "status": "cloned", "localPath": str(local_path)})
        else:
            reason = f"git clone exited with code {completed.returncode}"
            message = (completed.stderr or completed.stdout).strip()
            if message:
                reason = f"{reason}: {message.splitlines()[-1]}"
            results.append(
                {
                    "name": repo["name"],
                    "status": "failed",
                    "reason": reason,
                    "hint": "Check SSH key, repository permission, remote URL, or destination directory.",
                }
            )
    _save_state(config, state)
    return results


def _load_registry(config: dict) -> dict:
    path = Path(config["registryFile"])
    if not path.exists():
        return {"repositories": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("repositories", [])
    return data


def _save_registry(config: dict, registry: dict) -> None:
    _write_json(Path(config["registryFile"]), registry)


def _load_state(config: dict) -> dict:
    path = Path(config["localStateFile"])
    if not path.exists():
        return {"repositories": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("repositories", {})
    return data


def _save_state(config: dict, state: dict) -> None:
    _write_json(Path(config["localStateFile"]), state)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _find_repo(registry: dict, name: str) -> dict | None:
    for repo in registry["repositories"]:
        if repo["name"] == name:
            return repo
    return None


def _find_repo_by_canonical(registry: dict, canonical: str) -> dict | None:
    for repo in registry["repositories"]:
        if repo["canonicalGitUrl"] == canonical:
            return repo
    return None


def _require_repo(registry: dict, name: str) -> dict:
    repo = _find_repo(registry, name)
    if not repo:
        _fail(f"repository not found: {name}")
    return repo


def _validate_local_path(path: str, canonical: str) -> Path:
    local_path = Path(path).expanduser().resolve()
    ok, message = _local_path_matches(local_path, canonical)
    if not ok:
        _fail(message)
    return local_path


def _local_path_matches(path: str | Path, canonical: str) -> tuple[bool, str]:
    local_path = Path(path).expanduser().resolve()
    if not local_path.exists():
        return False, f"local path does not exist: {local_path}"
    if not _git_toplevel(local_path):
        return False, f"local path is not a git repository: {local_path}"
    remotes = _read_remotes(local_path)
    remote_canonicals = {normalize_git_url(r["url"]) for r in remotes if r["url"]}
    if canonical not in remote_canonicals:
        return False, f"local path remote does not match repository: {local_path}"
    return True, ""


def _fail(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(1)


def _version() -> str:
    pyproject = Path(__file__).with_name("pyproject.toml")
    if pyproject.exists():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return data["project"]["version"]
    try:
        return metadata.version(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        return VERSION


def _has_git_metadata(path: Path) -> bool:
    return (path / ".git").exists()


def _git_toplevel(path: Path) -> Path | None:
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if result.returncode != 0:
        return None
    return Path(result.stdout.strip()).resolve()


def _read_remotes(path: Path) -> list[dict]:
    result = subprocess.run(
        ["git", "-C", str(path), "remote", "-v"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if result.returncode != 0:
        return []

    remotes = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        direction = parts[2].strip("()")
        remotes.append(
            {
                "name": parts[0],
                "url": parts[1],
                "direction": direction,
            }
        )
    return remotes


def _unique_remotes(remotes: list[dict], local_path: str) -> list[dict]:
    seen = set()
    unique = []
    for remote in remotes:
        key = (remote["name"], remote["url"], remote["direction"], local_path)
        if key in seen:
            continue
        seen.add(key)
        unique.append({**remote, "canonicalUrl": normalize_git_url(remote["url"]), "localPath": local_path})
    return unique


def _repo_name(canonical_urls: list[str], path: Path) -> str:
    if canonical_urls:
        return canonical_urls[0].rstrip("/").split("/")[-1]
    return path.name


if __name__ == "__main__":
    raise SystemExit(main())
