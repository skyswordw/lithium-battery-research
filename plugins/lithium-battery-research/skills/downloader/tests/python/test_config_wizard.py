import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
SCRIPT = ROOT / "scripts" / "configure_school.py"


class ConfigWizardTest(unittest.TestCase):
    def _modules(self, config_dir: str):
        os.environ["LIT_DL_CONFIG_DIR"] = config_dir
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        config = importlib.import_module("config")
        wizard = importlib.import_module("wizard")
        return importlib.reload(config), importlib.reload(wizard)

    def test_start_requests_only_a_user_supplied_https_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, wizard = self._modules(tmp)
            prompt = wizard.Wizard().start()
        self.assertIn("HTTPS", prompt)
        self.assertIn("authorized", prompt)
        self.assertNotRegex(prompt.casefold(), r"school|university|sso|carsi|preset")

    def test_infer_is_local_and_does_not_derive_identity_or_auth_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, wizard = self._modules(tmp)
            result = wizard.infer_access_from_url("https://library.example/resources#section")
        self.assertEqual(result["entry_type"], "user_supplied_resource")
        self.assertEqual(result["entry_host"], "library.example")
        self.assertEqual(result["resource_entry"], "https://library.example/resources")
        self.assertEqual(result["network_requests"], 0)
        self.assertNotIn("institution_hint", result)
        self.assertNotIn("sso_domain", result)

    def test_runtime_url_flow_saves_minimal_private_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config, wizard = self._modules(tmp)
            result = wizard.Wizard().configure_from_url("https://library.example/resources")
            saved = Path(result["path"])
            data = json.loads(saved.read_text(encoding="utf-8"))
            mode = saved.stat().st_mode & 0o777
        self.assertEqual(saved.name, "access.json")
        self.assertEqual(mode, 0o600)
        self.assertEqual(data["access"]["resource_entry_url"], "https://library.example/resources")
        self.assertNotIn("school", data)
        self.assertNotIn("auth", data)
        self.assertEqual(config.validate(data), [])

    def test_rejects_embedded_credentials_and_non_https_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, wizard = self._modules(tmp)
            for url in ("http://library.example/resources", "https://user:secret@library.example/resources"):
                with self.subTest(url=url):
                    result = wizard.Wizard().handle_step1(url)
                    self.assertEqual(result["next"], "retry")

    def test_no_school_preset_assets_or_loader_are_distributed(self):
        self.assertFalse((ROOT / "data" / "schools.yaml").exists())
        self.assertFalse((SRC / "schools_loader.py").exists())

    def test_public_runtime_has_no_bundled_organization_identity_or_login_endpoint(self):
        forbidden = (
            re.compile(r"重庆大学", re.I),
            re.compile(r"\bCQU\b", re.I),
            re.compile(r"cas\.cqu|jaccount\.sjtu|idp\.sjtu", re.I),
        )
        corpus = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in ROOT.rglob("*")
            if path.is_file()
            and "tests" not in path.parts
            and path.suffix.lower() in {".md", ".json", ".mjs", ".py", ".tsv", ".yaml", ".yml"}
        )
        self.assertFalse([pattern.pattern for pattern in forbidden if pattern.search(corpus)])

    def test_cli_show_reports_missing_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["LIT_DL_CONFIG_DIR"] = tmp
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "show"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("not configured", result.stdout)

    def test_cli_url_configures_from_runtime_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["LIT_DL_CONFIG_DIR"] = tmp
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "url", "https://library.example/resources"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
            saved = json.loads((Path(tmp) / "access.json").read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])
        self.assertEqual(saved["access"]["resource_entry_url"], "https://library.example/resources")

    def test_cli_infer_does_not_save_or_contact_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["LIT_DL_CONFIG_DIR"] = tmp
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "infer", "https://library.example/resources"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
            self.assertFalse((Path(tmp) / "access.json").exists())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["network_requests"], 0)

    def test_cli_has_no_preset_or_list_commands(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "preset", "anything"],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("preset", result.stdout)

    def test_cli_updates_user_supplied_discovery_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["LIT_DL_CONFIG_DIR"] = tmp
            configured = subprocess.run(
                [sys.executable, str(SCRIPT), "url", "https://library.example/resources"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
            self.assertEqual(configured.returncode, 0, configured.stderr)
            updated = subprocess.run(
                [sys.executable, str(SCRIPT), "cnki-url", "https://search.example/cnki"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
            saved = json.loads((Path(tmp) / "access.json").read_text(encoding="utf-8"))
        self.assertEqual(updated.returncode, 0, updated.stderr)
        self.assertEqual(saved["discovery"]["cnki_url"], "https://search.example/cnki")

    def test_health_check_is_local_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["LIT_DL_CONFIG_DIR"] = tmp
            subprocess.run(
                [sys.executable, str(SCRIPT), "url", "https://library.example/resources"],
                cwd=ROOT,
                env=env,
                check=True,
                capture_output=True,
            )
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "health"],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["network_requests"], 0)


if __name__ == "__main__":
    unittest.main()
