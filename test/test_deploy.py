"""Guard against deployments before a verified external database migration."""
import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("deploy", Path(__file__).parents[1] / "scripts/deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.app = {
            "autoScaling": {"min": 1, "max": 1},
            "regionSettings": {"allowedRegionIds": ["DE"], "requiredRegionIds": ["DE"]},
            "containerTemplates": [
                {"name": "web", "imageNamespace": "klausbreyer", "imageName": "pokerhans"},
            ],
        }

    def test_refuses_scaling_and_unmigrated_sidecar(self):
        self.assertEqual(deploy.validate(self.app, {})["name"], "web")
        changed = copy.deepcopy(self.app)
        changed["autoScaling"] = {"min": 1, "max": 2}
        with self.assertRaises(RuntimeError):
            deploy.validate(changed, {})
        self.app["containerTemplates"].append({"name": "postgres"})
        with self.assertRaisesRegex(RuntimeError, "migration must finish"):
            deploy.validate(self.app, {})

    def test_database_secret_preserves_other_environment(self):
        url = "postgresql://user:password@db.example.com/pokerhans?ssl=true"
        environment = [{"name": "SECRET_KEY_BASE", "value": "keep"},
                       {"name": "DATABASE_URL", "value": url}]
        self.assertEqual(deploy.database_environment({"environmentVariables": environment}, url),
                         environment)

    def test_removes_the_scheduler_override_so_the_image_value_applies(self):
        url = "postgresql://user:password@db.example.com/pokerhans"
        web = {"environmentVariables": [{"name": "PORT", "value": "4000"},
                                        {"name": "ERL_FLAGS", "value": "+S 2:2"},
                                        {"name": "DATABASE_URL", "value": url}]}
        self.assertEqual(deploy.database_environment(web, url), [
            {"name": "PORT", "value": "4000"}, {"name": "DATABASE_URL", "value": url}])

    def test_refuses_missing_local_or_changed_database(self):
        web = {"environmentVariables": [{"name": "DATABASE_URL",
                                        "value": "postgresql://db.example.com/original"}]}
        for url in (None, "", "postgresql://localhost/pokerhans", "https://db.example.com/db",
                    "postgresql://db.example.com/another", "postgresql://[invalid/db"):
            with self.subTest(url=url), self.assertRaises(RuntimeError):
                deploy.database_environment(web, url)

    def test_accepts_rotated_credentials_for_the_same_database(self):
        web = {"environmentVariables": [
            {"name": "SECRET_KEY_BASE", "value": "keep"},
            {"name": "DATABASE_URL", "value": "postgresql://user:old@db.example.com/pokerhans?ssl=true"}]}
        # The default port and the ignored `ssl` parameter do not change the target.
        for url in ("postgresql://user:new@db.example.com/pokerhans?ssl=true",
                    "postgres://other:new%40@db.example.com:5432/pokerhans"):
            with self.subTest(url=url):
                self.assertEqual(deploy.database_environment(web, url), [
                    {"name": "SECRET_KEY_BASE", "value": "keep"},
                    {"name": "DATABASE_URL", "value": url}])

    def test_names_the_changed_target_without_revealing_credentials(self):
        web = {"environmentVariables": [{"name": "DATABASE_URL",
                                        "value": "postgresql://user:oldsecret@db.example.com/pokerhans"}]}
        for url, part in (("postgresql://user:newsecret@db2.example.com/pokerhans", "host"),
                          ("postgresql://user:newsecret@db.example.com:5433/pokerhans", "port"),
                          ("postgresql://user:newsecret@db.example.com/other", "database"),
                          ("postgresql://user:newsecret@db.example.com/pokerhans?hostname=evil", "parameters")):
            with self.subTest(part=part):
                with self.assertRaisesRegex(RuntimeError, rf"\({part}\)") as error:
                    deploy.database_environment(web, url)
                self.assertNotIn("secret", str(error.exception))

    def deploy_with(self, url, current_digest="sha256:same"):
        """Run a deployment against a fake Bunny API and return the PATCH bodies."""
        web = self.app["containerTemplates"][0]
        web.update(id="web-id", imageRegistryId="1", imageDigest=current_digest, environmentVariables=[
            {"name": "DATABASE_URL", "value": "postgresql://user:old@db.example.com/pokerhans"}])
        patches = []

        def api(method, path, body=None):
            if method == "PATCH":
                patches.append(body)
                web.update(imageDigest=body["imageDigest"], environmentVariables=body["environmentVariables"])
            if path.endswith("/digest"):
                return {"digest": "sha256:same"}
            if path.endswith("/overview"):
                name = "new" if patches else "old"
                return {"status": "active", "regions": [{"pods": [{"name": name, "status": "ready"}]}]}
            return copy.deepcopy(self.app)

        with patch.object(deploy, "api", side_effect=api), patch.object(deploy, "check_http"), \
                patch.object(deploy.time, "sleep"), patch.dict(deploy.os.environ, {"DATABASE_URL": url}), \
                patch("builtins.print"):
            deploy.deploy({"app_id": "test"}, "commit")
        return patches

    def test_rotated_credentials_redeploy_an_unchanged_image(self):
        url = "postgresql://user:new@db.example.com/pokerhans"
        patches = self.deploy_with(url)
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0]["environmentVariables"], [{"name": "DATABASE_URL", "value": url}])

    def test_skips_an_unchanged_image_and_database_url(self):
        self.assertEqual(self.deploy_with("postgresql://user:old@db.example.com/pokerhans"), [])

    def test_waits_for_rolling_update_to_settle(self):
        response = {"status": "active", "regions": [{"pods": [
            {"name": "one", "status": "ready"}, {"name": "two", "status": "ready"}]}]}
        with patch.object(deploy, "api", return_value=response):
            self.assertIsNone(deploy.ready_pod("/mc/apps/test"))
        response["regions"][0]["pods"] = [{"name": "new", "status": "ready"}]
        with patch.object(deploy, "api", return_value=response):
            self.assertEqual(deploy.ready_pod("/mc/apps/test"), "new")


if __name__ == "__main__":
    unittest.main()
