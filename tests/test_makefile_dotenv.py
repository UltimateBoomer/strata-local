"""The Makefile reads .env (README: Remote host), so the per-machine values are written once instead of exported in
every shell. The environment beats the file (MAKEFLAGS += -e) and `make VAR=...` beats both. GNU make's variable
database (-p) is how these are observed: it prints every name make would hand to podman compose or to a script."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MAKENV = ('CONTAINER_CONNECTION', 'CONTAINER_HOST', 'STRATA_MODEL', 'STRATA_PORT', 'STRATA_BIND_ADDRESS',
          'STRATA_GPU', 'HIP_ARCHITECTURES')


class MakefileEnvTests(unittest.TestCase):
    def variables(self, dotenv=None, env=None, arguments=()):
        """The values make gives those names in an otherwise empty checkout of its own: `make -C` there, reading the
        repository's Makefile and that directory's .env. Nothing of the developer's shell may leak in."""
        environ = {k: v for k, v in os.environ.items()
                   if not k.startswith(('CONTAINER_', 'STRATA_', 'DEPLOY_')) and k != 'MAKEFLAGS'}
        environ.update(env or {})
        with tempfile.TemporaryDirectory() as tmp:
            if dotenv is not None:
                Path(tmp, '.env').write_text(dotenv)
            database = subprocess.run(
                ['make', '-C', tmp, '-f', str(ROOT / 'Makefile'), '-n', '-p', *arguments],
                capture_output=True, text=True, env=environ).stdout
        found = {}
        for name, value in re.findall(r'^({}) = (.*)$'.format('|'.join(MAKENV), ), database, re.M):
            found.setdefault(name, set()).add(value)
        return {name: found.get(name, set()) for name in MAKENV}

    def test_dotenv_names_the_machine(self):
        variables = self.variables('CONTAINER_CONNECTION=from-dotenv\nHIP_ARCHITECTURES=gfx1101\n')
        self.assertEqual(variables['CONTAINER_CONNECTION'], {'from-dotenv'})
        self.assertEqual(variables['HIP_ARCHITECTURES'], {'gfx1101'})

    def test_without_dotenv_the_defaults_hold(self):
        """A checkout with no .env is the README's `export CONTAINER_CONNECTION` route: no connection is defined at
        all (not exported empty, which podman would take as a connection name), and the Makefile's own defaults
        survive — which they do not if a name is exported before its `NAME ?= default`."""
        variables = self.variables()
        self.assertEqual(variables['CONTAINER_CONNECTION'], set())
        self.assertEqual(variables['CONTAINER_HOST'], set())
        self.assertEqual(variables['STRATA_MODEL'], {'qwen'})
        self.assertEqual(variables['STRATA_PORT'], {'9931'})
        self.assertEqual(variables['STRATA_BIND_ADDRESS'], {'127.0.0.1'})
        self.assertEqual(variables['STRATA_GPU'], {'0'})

    def test_the_environment_beats_dotenv(self):
        """MAKEFLAGS += -e, so a stale `export CONTAINER_CONNECTION` still wins over the file — the same order podman
        compose and scripts/deploy-env.sh use."""
        variables = self.variables('CONTAINER_CONNECTION=from-dotenv\n', env={'CONTAINER_CONNECTION': 'from-env'})
        self.assertEqual(variables['CONTAINER_CONNECTION'], {'from-env'})

    def test_the_command_line_beats_both(self):
        variables = self.variables('CONTAINER_CONNECTION=from-dotenv\n', env={'CONTAINER_CONNECTION': 'from-env'},
                                   arguments=['CONTAINER_CONNECTION=from-command-line'])
        self.assertEqual(variables['CONTAINER_CONNECTION'], {'from-command-line'})


if __name__ == '__main__':
    unittest.main()
