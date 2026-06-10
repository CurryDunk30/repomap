import contextlib
import io
import json
import os
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from repo_local_mapper import build_mapping, discover_git_repos, main, normalize_git_url


class RepoLocalMapperTests(unittest.TestCase):
    def test_normalize_git_url_handles_common_remote_forms(self):
        variants = [
            "git@github.com:org/repo.git",
            "https://github.com/org/repo.git",
            "https://github.com/org/repo",
            "ssh://git@github.com/org/repo.git",
        ]

        self.assertEqual(
            {normalize_git_url(url) for url in variants},
            {"github.com/org/repo"},
        )

    def test_discovers_git_repos_under_roots(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "team" / "service"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            self.assertEqual(discover_git_repos([root]), [repo.resolve()])

    def test_build_mapping_groups_paths_by_canonical_remote_and_keeps_urls(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "first"
            second = root / "second"
            for repo in (first, second):
                repo.mkdir()
                subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            subprocess.run(
                ["git", "remote", "add", "origin", "git@github.com:org/repo.git"],
                cwd=first,
                check=True,
            )
            subprocess.run(
                ["git", "remote", "add", "upstream", "https://github.com/org/repo.git"],
                cwd=first,
                check=True,
            )
            subprocess.run(
                ["git", "remote", "add", "origin", "https://github.com/org/repo"],
                cwd=second,
                check=True,
            )

            records = build_mapping([first, second])

            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["repositoryName"], "repo")
            self.assertEqual(records[0]["canonicalGitUrls"], ["github.com/org/repo"])
            self.assertEqual(
                records[0]["gitUrls"],
                [
                    "git@github.com:org/repo.git",
                    "https://github.com/org/repo",
                    "https://github.com/org/repo.git",
                ],
            )
            self.assertEqual(
                records[0]["localPaths"],
                [str(first.resolve()), str(second.resolve())],
            )

    def test_cli_json_shape_is_serializable(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            payload = json.dumps(build_mapping([repo]))

            self.assertIn('"repositoryName": "repo"', payload)

    def test_legacy_scan_shorthand_requires_scan_subcommand(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            output = root / "reports" / "repos.json"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            stderr = io.StringIO()

            with contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    main(["--output", str(output), str(root)])

            self.assertEqual(raised.exception.code, 2)
            self.assertIn("invalid choice", stderr.getvalue())
            self.assertFalse(output.exists())

    def test_scan_subcommand_writes_json_to_output_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            scan_named_repo = root / "scan"
            repo = root / "projects" / "repo"
            output = root / "reports" / "repos.json"
            scan_named_repo.mkdir()
            repo.mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=scan_named_repo, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)

            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                exit_code = main(["scan", str(repo), "--output", str(output)])
            finally:
                os.chdir(previous_cwd)

            self.assertEqual(exit_code, 0)
            payload = json.loads(output.read_text())
            self.assertEqual(len(payload), 1)
            self.assertEqual(payload[0]["repositoryName"], "repo")

    def test_cli_prints_version_without_roots(self):
        stdout = io.StringIO()

        with contextlib.redirect_stdout(stdout):
            with self.assertRaises(SystemExit) as raised:
                main(["--version"])

        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(stdout.getvalue().strip(), "repomap 0.1.2")

    def test_package_exposes_only_short_cli_name(self):
        pyproject = tomllib.loads(Path("pyproject.toml").read_text())

        scripts = pyproject["project"]["scripts"]

        self.assertIn("repomap", scripts)
        self.assertNotIn("repo-local-mapper", scripts)

    def test_init_creates_default_registry_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)

                self.assertEqual(main(["init"]), 0)
            finally:
                os.chdir(previous_cwd)

            config = json.loads((root / "repomap.config.json").read_text())
            registry = json.loads((root / "repos.json").read_text())
            state = json.loads((root / "repo-local-state.json").read_text())

            self.assertEqual(config["registryFile"], "./repos.json")
            self.assertEqual(config["localStateFile"], "./repo-local-state.json")
            self.assertEqual(config["defaultCloneDir"], "./tmp_projects")
            self.assertEqual(registry, {"repositories": []})
            self.assertEqual(state, {"repositories": {}})
            self.assertTrue((root / "tmp_projects").is_dir())

    def test_add_list_get_and_remove_repository(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            previous_cwd = Path.cwd()
            stdout = io.StringIO()
            try:
                os.chdir(root)
                main(["init"])
                main(["add", "--name", "api", "--git-url", "git@github.com:org/api.git", "--description", "api service"])

                with contextlib.redirect_stdout(stdout):
                    main(["list"])
                listed = json.loads(stdout.getvalue())

                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    main(["get", "api"])
                got = json.loads(stdout.getvalue())

                main(["remove", "api"])
            finally:
                os.chdir(previous_cwd)

            registry = json.loads((root / "repos.json").read_text())
            self.assertEqual(listed[0]["name"], "api")
            self.assertEqual(got["canonicalGitUrl"], "github.com/org/api")
            self.assertEqual(got["description"], "api service")
            self.assertEqual(registry, {"repositories": []})

    def test_registry_and_state_file_can_be_overridden_per_command(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry_file = root / "team-repos.json"
            state_file = root / "local-state.json"
            stdout = io.StringIO()
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                main([
                    "add",
                    "--registry-file",
                    str(registry_file),
                    "--local-state-file",
                    str(state_file),
                    "--name",
                    "api",
                    "--git-url",
                    "git@github.com:org/api.git",
                ])

                with contextlib.redirect_stdout(stdout):
                    main(["list", "--registry-file", str(registry_file)])
            finally:
                os.chdir(previous_cwd)

            self.assertFalse((root / "repos.json").exists())
            self.assertFalse((root / "repo-local-state.json").exists())
            self.assertTrue(registry_file.exists())
            self.assertTrue(state_file.exists())
            self.assertEqual(json.loads(stdout.getvalue())[0]["name"], "api")

    def test_add_with_valid_path_updates_local_state(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "api"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", "git@github.com:org/api.git"], cwd=repo, check=True)
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                main(["init"])
                exit_code = main([
                    "add",
                    "--name",
                    "api",
                    "--git-url",
                    "git@github.com:org/api.git",
                    "--path",
                    str(repo),
                ])
            finally:
                os.chdir(previous_cwd)

            state = json.loads((root / "repo-local-state.json").read_text())
            self.assertEqual(exit_code, 0)
            self.assertEqual(state["repositories"]["github.com/org/api"]["localPath"], str(repo.resolve()))

    def test_add_with_invalid_path_does_not_write_partial_records(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_path = root / "missing"
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                main(["init"])

                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        main(["add", "--name", "api", "--git-url", "git@github.com:org/api.git", "--path", str(bad_path)])
            finally:
                os.chdir(previous_cwd)

            registry = json.loads((root / "repos.json").read_text())
            state = json.loads((root / "repo-local-state.json").read_text())
            self.assertEqual(raised.exception.code, 1)
            self.assertEqual(registry, {"repositories": []})
            self.assertEqual(state, {"repositories": {}})

    def test_update_repo_and_path_commands(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "api"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=repo, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", "git@github.com:org/api-renamed.git"], cwd=repo, check=True)
            previous_cwd = Path.cwd()
            try:
                os.chdir(root)
                main(["init"])
                main(["add", "--name", "api", "--git-url", "git@github.com:org/api.git"])
                main([
                    "update",
                    "repo",
                    "api",
                    "--git-url",
                    "git@github.com:org/api-renamed.git",
                    "--description",
                    "renamed api",
                ])
                main(["update", "set-path", "api", str(repo)])
                main(["update", "unset-path", "api"])
            finally:
                os.chdir(previous_cwd)

            registry = json.loads((root / "repos.json").read_text())
            state = json.loads((root / "repo-local-state.json").read_text())
            self.assertEqual(registry["repositories"][0]["canonicalGitUrl"], "github.com/org/api-renamed")
            self.assertEqual(registry["repositories"][0]["description"], "renamed api")
            self.assertEqual(state, {"repositories": {}})

    def test_refresh_removes_invalid_local_paths_and_keeps_valid_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "valid"
            wrong = root / "wrong"
            valid.mkdir()
            wrong.mkdir()
            subprocess.run(["git", "init"], cwd=valid, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", "git@github.com:org/valid.git"], cwd=valid, check=True)
            subprocess.run(["git", "init"], cwd=wrong, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", "git@github.com:org/other.git"], cwd=wrong, check=True)
            previous_cwd = Path.cwd()
            stdout = io.StringIO()
            try:
                os.chdir(root)
                main(["init"])
                main(["add", "--name", "valid", "--git-url", "git@github.com:org/valid.git", "--path", str(valid)])
                main(["add", "--name", "wrong", "--git-url", "git@github.com:org/wrong.git"])
                main(["add", "--name", "missing", "--git-url", "git@github.com:org/missing.git"])
                state = json.loads((root / "repo-local-state.json").read_text())
                state["repositories"]["github.com/org/wrong"] = {
                    "localPath": str(wrong),
                    "lastStatus": "ok",
                    "lastMessage": "",
                }
                state["repositories"]["github.com/org/missing"] = {
                    "localPath": str(root / "missing"),
                    "lastStatus": "ok",
                    "lastMessage": "",
                }
                (root / "repo-local-state.json").write_text(json.dumps(state), encoding="utf-8")

                with contextlib.redirect_stdout(stdout):
                    main(["refresh"])
            finally:
                os.chdir(previous_cwd)

            refreshed = json.loads((root / "repo-local-state.json").read_text())
            result = json.loads(stdout.getvalue())
            self.assertEqual(set(refreshed["repositories"]), {"github.com/org/valid"})
            self.assertEqual(
                {item["name"]: item["status"] for item in result},
                {"valid": "ok", "wrong": "removed", "missing": "removed"},
            )

    def test_clone_missing_clones_repositories_and_reports_failures(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            remotes = root / "remotes"
            remotes.mkdir()
            good_remote = remotes / "api.git"
            subprocess.run(["git", "init", "--bare", str(good_remote)], check=True, stdout=subprocess.DEVNULL)
            clone_dir = root / "clones"
            previous_cwd = Path.cwd()
            stdout = io.StringIO()
            try:
                os.chdir(root)
                main(["init"])
                main(["add", "--name", "api", "--git-url", str(good_remote)])
                main(["add", "--name", "missing", "--git-url", str(remotes / "missing.git")])

                with contextlib.redirect_stdout(stdout):
                    main(["clone-missing", "--clone-dir", str(clone_dir)])
            finally:
                os.chdir(previous_cwd)

            result = json.loads(stdout.getvalue())
            state = json.loads((root / "repo-local-state.json").read_text())
            by_name = {item["name"]: item for item in result}
            self.assertEqual(by_name["api"]["status"], "cloned")
            self.assertTrue((clone_dir / "api" / ".git").exists())
            self.assertEqual(state["repositories"][normalize_git_url(str(good_remote))]["localPath"], str((clone_dir / "api").resolve()))
            self.assertEqual(by_name["missing"]["status"], "failed")
            self.assertIn("git clone exited with code", by_name["missing"]["reason"])

    def test_sync_refreshes_then_clones_missing_repositories(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            remotes = root / "remotes"
            remotes.mkdir()
            remote = remotes / "api.git"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, stdout=subprocess.DEVNULL)
            old_path = root / "old"
            old_path.mkdir()
            subprocess.run(["git", "init"], cwd=old_path, check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=old_path, check=True)
            clone_dir = root / "synced"
            previous_cwd = Path.cwd()
            stdout = io.StringIO()
            try:
                os.chdir(root)
                main(["init"])
                main(["add", "--name", "api", "--git-url", str(remote), "--path", str(old_path)])
                state = json.loads((root / "repo-local-state.json").read_text())
                state["repositories"][normalize_git_url(str(remote))]["localPath"] = str(root / "deleted")
                (root / "repo-local-state.json").write_text(json.dumps(state), encoding="utf-8")

                with contextlib.redirect_stdout(stdout):
                    main(["sync", "--clone-dir", str(clone_dir)])
            finally:
                os.chdir(previous_cwd)

            result = json.loads(stdout.getvalue())
            state = json.loads((root / "repo-local-state.json").read_text())
            self.assertEqual(result["refresh"][0]["status"], "removed")
            self.assertEqual(result["cloneMissing"][0]["status"], "cloned")
            self.assertEqual(state["repositories"][normalize_git_url(str(remote))]["localPath"], str((clone_dir / "api").resolve()))


if __name__ == "__main__":
    unittest.main()
