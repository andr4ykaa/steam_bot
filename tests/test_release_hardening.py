from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseHardeningTest(unittest.TestCase):
    def test_runtime_database_role_is_not_the_cluster_admin(self) -> None:
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
        role_script = (
            ROOT / "docker" / "postgres" / "01-create-app-role.sh"
        ).read_text(encoding="utf-8")

        self.assertIn("POSTGRES_USER: steam_bot", compose)
        self.assertIn("POSTGRES_APP_USER: steam_bot_app", compose)
        self.assertNotIn("steam_bot_admin", compose)
        self.assertIn("postgresql://steam_bot_app:", env_example)
        self.assertNotIn("postgresql://steam_bot:", env_example)
        for attribute in (
            "NOSUPERUSER",
            "NOCREATEDB",
            "NOCREATEROLE",
            "NOINHERIT",
            "NOREPLICATION",
        ):
            self.assertIn(attribute, role_script)
        self.assertIn("ALTER TABLE %I.%I OWNER TO %I", role_script)
        self.assertIn("ALTER SEQUENCE %I.%I OWNER TO %I", role_script)

    def test_workflow_uses_immutable_actions_and_locked_dependencies(self) -> None:
        workflow = (
            ROOT / ".github" / "workflows" / "tests.yml"
        ).read_text(encoding="utf-8")
        action_refs = re.findall(r"uses:\s+[^@\s]+@([^\s#]+)", workflow)

        self.assertGreaterEqual(len(action_refs), 4)
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in action_refs))
        self.assertIn("--require-hashes -r requirements.lock", workflow)
        self.assertIn("python -m pip_audit -r requirements.lock", workflow)
        self.assertIn("run_postgres_volume_upgrade_test.sh", workflow)

    def test_vulnerable_soupsieve_range_cannot_be_resolved(self) -> None:
        direct_requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")

        self.assertIn("soupsieve>=4.0,<5.0", direct_requirements)
        match = re.search(r"^soupsieve==(\d+)\.", lock, flags=re.MULTILINE)
        self.assertIsNotNone(match)
        self.assertGreaterEqual(int(match.group(1)), 4)


if __name__ == "__main__":
    unittest.main()
