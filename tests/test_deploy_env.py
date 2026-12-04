"""scripts/deploy-env.sh: the .env reader of the scripts run by hand (config-volume.sh, register-podman-secrets.sh).
They are sourced under `set -eu`, so the helper is sourced the same way here."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
SHELLS = [s for s in ('sh', 'bash', 'dash') if shutil.which(s)]
NAMES = ('CONTAINER_CONNECTION', 'CONTAINER_HOST')


def source(root):
    """Source the helper and call dotenv_container_env on `root`, as a script of this repository does; print what each
    name holds afterwards ([] when unset). Nothing of the developer's own shell is allowed to leak in."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('CONTAINER_', 'STRATA_', 'DEPLOY_')) and k != 'MAKEFLAGS'}
    script = '. "{}/scripts/deploy-env.sh"\ndotenv_container_env "{}"'.format(ROOT, root)
    # ${name:-} so an unset name prints [] rather than ending this -u shell, ${name+x} to tell unset from empty
    script += ''.join('\necho "' + n + '[${' + n + ':-}][${' + n + ':+x}]"' for n in NAMES)
    return subprocess.run(['sh', '-eu', '-c', script], capture_output=True, text=True, env=env, cwd=root)


class DeployEnvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def written(self, text):
        (self.root / '.env').write_text(text)
        return self.root

    def test_dotenv_names_the_podman(self):
        """A comment line, quotes around a socket URL, and a repeated name (the last line wins)."""
        root = self.written('# which Podman to deploy to\nCONTAINER_CONNECTION=ignored\n'
                            'CONTAINER_CONNECTION=from-dotenv\n'
                            'CONTAINER_HOST="ssh://podman-svc@192.168.0.66/run/user/962/podman/podman.sock"\n')
        out = source(root).stdout
        self.assertIn('CONTAINER_CONNECTION[from-dotenv]', out)
        self.assertIn('CONTAINER_HOST[ssh://podman-svc@192.168.0.66/run/user/962/podman/podman.sock]', out)

    def test_the_environment_wins(self):
        """As it does for make, whose Makefile sets MAKEFLAGS += -e."""
        root = self.written('CONTAINER_CONNECTION=from-dotenv\n')
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('CONTAINER_', 'STRATA_', 'DEPLOY_')) and k != 'MAKEFLAGS'}
        env['CONTAINER_CONNECTION'] = 'from-env'
        script = '. "{}/scripts/deploy-env.sh"\ndotenv_container_env "{}"\necho "[$CONTAINER_CONNECTION]"'.format(
            ROOT, root)
        self.assertEqual(subprocess.run(['sh', '-eu', '-c', script], capture_output=True, text=True,
                                        env=env, cwd=root).stdout.strip(), '[from-env]')

    def test_a_name_missing_from_dotenv_stays_unset(self):
        """Not exported empty: a script decides between a connection and a socket URL by whether the name is set.
        Under `set -eu` a skipped name must also not end the script, which is why the helper tests with `if`."""
        root = self.written('HIP_ARCHITECTURES=gfx1101\r\nCONTAINER_HOST=\'ssh://h/s\'\n')  # a Windows-written file
        out = source(root).stdout
        self.assertIn('CONTAINER_CONNECTION[][]', out)   # unset, and not exported empty either
        self.assertIn("CONTAINER_HOST[ssh://h/s]", out)

    def test_no_dotenv_at_all(self):
        """A checkout without .env (the README's `export CONTAINER_CONNECTION` route) is not an error."""
        self.assertEqual(source(self.root).returncode, 0)

    def test_the_posix_shells_agree(self):
        """The scripts that source this run under whatever /bin/sh is; the helper uses no shell extension."""
        root = self.written('CONTAINER_CONNECTION=from-dotenv\n')
        for shell in SHELLS:
            with self.subTest(shell=shell):
                script = '. "{}/scripts/deploy-env.sh"\ndotenv_container_env "{}"\n' \
                         'echo "[$CONTAINER_CONNECTION]"'.format(ROOT, root)
                result = subprocess.run([shell, '-eu', '-c', script], capture_output=True, text=True,
                                        env={k: v for k, v in os.environ.items() if not k.startswith('CONTAINER_')})
                self.assertEqual(result.stdout.strip(), '[from-dotenv]', result.stderr)


if __name__ == '__main__':
    unittest.main()
