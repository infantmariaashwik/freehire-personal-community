"""Unix installer control flow, using fake Docker and curl; never touches real containers."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        shutil.copy(Path(__file__).parents[1]/"install.sh", self.root)
        (self.bin/"docker").write_text("""#!/bin/sh
printf '%s\n' "$*" >> "$MOCK_LOG"
case "$1 $2" in
'context inspect') echo 'unix:///var/run/docker.sock';;
'info --format') echo "${MOCK_ENGINE:-linux/aarch64}";;
'volume ls') if [ "${MOCK_EXISTING:-}" = 'yes' ]; then echo 'freehire-personal_pgdata'; fi;;
'ps -a') ;;
'compose version') ;;
'compose --project-name') case " $* " in
    *" build app web "*) if [ "${MOCK_BUILD_FAIL:-}" = yes ]; then exit 1; fi;;
esac;;
*) exit 42;;
esac
exit 0
""")
        (self.bin/"curl").write_text("#!/bin/sh\nexit 0\n")
        (self.bin/"df").write_text("""#!/bin/sh
echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'
echo "/dev/mock 100000000 1000000 ${MOCK_FREE_KIB:-50000000} 1% /"
""")
        for path in self.bin.iterdir():
            path.chmod(0o755)
        self.log = self.root/"docker.log"
        self.env = dict(os.environ, PATH=str(self.bin)+":"+os.environ["PATH"], MOCK_LOG=str(self.log))
        self.env.pop("DOCKER_HOST", None)

    def invoke(self, *args, **changes):
        return subprocess.run(["bash", "install.sh", *args], cwd=self.root, env=dict(self.env, **changes), text=True, capture_output=True)

    def settings(self):
        return dict(line.split("=", 1) for line in (self.root/".env.personal").read_text().splitlines())

    def test_fresh_arm_and_restart(self):
        result = self.invoke("--web-port", "8100", "--manager-port", "8101")
        self.assertEqual(result.returncode, 0, result.stderr)
        first = self.settings()
        self.assertEqual(first["FHP_PLATFORM"], "linux/arm64")
        self.assertEqual(first["FHP_WEB_PORT"], "8100")
        self.assertEqual(first["FHP_MANAGER_PORT"], "8101")
        keys = [first[key] for key in ["FHP_DB_PASSWORD", "FHP_JWT_SECRET", "FHP_MEILI_KEY"]]
        self.assertEqual(len(set(keys)), 3)
        for key in keys:
            self.assertRegex(key, "^[a-f0-9]{64}$")
            self.assertNotIn(key, result.stdout)
        self.assertEqual(stat.S_IMODE((self.root/".env.personal").stat().st_mode), 0o600)
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual(self.settings(), first)
        log = self.log.read_text()
        self.assertIn("up -d --no-build", log)
        self.assertNotIn("down -v", log)

    def test_intel_native(self):
        result = self.invoke(MOCK_ENGINE="linux/x86_64")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings()["FHP_PLATFORM"], "linux/amd64")

    def test_changed_port_is_rejected(self):
        self.assertEqual(self.invoke().returncode, 0)
        before = self.settings()
        self.assertNotEqual(self.invoke("--web-port", "8100").returncode, 0)
        self.assertEqual(before, self.settings())

    def test_existing_volume_without_credentials(self):
        result = self.invoke(MOCK_EXISTING="yes")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root/".env.personal").exists())

    def test_low_disk_fails_before_creating_secrets_or_building(self):
        result = self.invoke(MOCK_FREE_KIB="3145728")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Less than 10 GiB", result.stderr)
        self.assertFalse((self.root/".env.personal").exists())
        self.assertNotIn("build app web", self.log.read_text())

    def test_disk_warning_allows_install(self):
        result = self.invoke(MOCK_FREE_KIB="20971520")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("less than 30 GiB", result.stderr)

    def test_build_failure_never_starts(self):
        result = self.invoke(MOCK_BUILD_FAIL="yes")
        self.assertNotEqual(result.returncode, 0)
        log = self.log.read_text()
        self.assertNotIn("stop personal-sync", log)
        self.assertNotIn("up -d", log)


if __name__ == "__main__":
    unittest.main()
