import json
from pathlib import Path
import importlib.util
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import run_configs  # noqa: E402

spec = importlib.util.spec_from_file_location('model_init', Path(__file__).parents[1] / 'scripts/model-init.py')
init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init)

CONFIG = Path(__file__).parents[1] / 'config'
# the fork's engine options and settings that PolyStrata's engine and server do not have
FORK_ONLY = ('--conversation-cache-dir', '--conversation-cache-skip-tail', '--conversation-cache-live-tail')


class RunConfigTests(unittest.TestCase):
    def test_checked_in_models(self):
        configs, first = run_configs.build(CONFIG)
        self.assertEqual(first, 'q1')
        self.assertEqual(set(configs), {'q1', 'q3', 'q4', 'q4xl', 'q8xl', 'inkling'})
        for name, cfg in configs.items():
            self.assertTrue(cfg['switch_on_request'], name)
            self.assertIsInstance(cfg['args'], list, name)
            self.assertFalse({'engine', 'engine_env', 'models', 'default'} & set(cfg), name)
            self.assertFalse(set(FORK_ONLY) & set(cfg['args']), name)
            self.assertNotIn('STRATA_LOAD_IMAGE', cfg.get('env', {}), name)
        for q in ('q1', 'q3'):
            args = configs[q]['args']
            self.assertEqual(args[args.index('--pack') + 1], f'/data/pack-{q}')
            self.assertIn('--max-context', args)
            # the Strata engine reads pictures only when started with --vision (engine.vision)
            self.assertIn('--vision', args)
            self.assertEqual(configs[q]['env']['STRATA_GFX11_WMMA_DEFAULTS'], '0')
            self.assertEqual(configs[q]['aliases'], [q])
            self.assertEqual(configs[q]['exe'], '/opt/strata/engine/strata')
        ink = configs['inkling']
        self.assertEqual(ink['exe'], '/opt/strata/engine/strata-poly')
        # none of the Qwen engine's switches: its own hipBLASLt table, and rocBLAS's hipBLASLt backend; and its GPU
        # doorbell off, which wrote 2-5% slower on pc26 than routing on the host (README: Inkling 2 Mini)
        self.assertEqual(ink['env'], {'STRATA_HIPBLASLT_TUNING': '/config/gfx1101-hipblaslt-100000-inkling.txt',
                                      'STRATA_POLY_BELL': '0', 'ROCBLAS_USE_HIPBLASLT': '1'})
        self.assertIn('--kv-whole', ink['args'])
        # the Qwen4 quants: PolyStrata's engine reads the GGUF shards as they are (no pack, no engine built for the
        # model's shape), with the only cheap cache it takes for qwen4exp, its own expert profile format, and no
        # --vision (strata-poly has no such option; it takes a request's pictures from strata-vision instead)
        for q in ('q4', 'q4xl', 'q8xl'):
            args = configs[q]['args']
            self.assertEqual(configs[q]['exe'], '/opt/strata/engine/strata-poly', q)
            self.assertNotIn('--vision', args, q)
            self.assertEqual(args[args.index('--kv') + 1], 'q8_0', q)
            self.assertEqual(args[args.index('--max-context') + 1], '262144', q)
            self.assertTrue(args[args.index('--model') + 1].endswith('-00001-of-00002.gguf'), q)
            self.assertNotIn('--pack', args, q)
            # "off" starts strata-poly with --no-draft (the suffix drafter still runs); q4xl drafts with the
            # in-file MTP block, which measured 88 against 69 tokens/s decode on pc26 (q8xl's 62 GB makes the
            # guesses cost more than they save)
            self.assertEqual(configs[q]['drafting'], {'q4': 'off', 'q4xl': 'mtp', 'q8xl': 'off'}[q], q)
            # strata-poly's own profile format, written back after answers: never the pack's STRP expert-profile.bin
            if q != 'q8xl':
                self.assertEqual(args[args.index('--expert-profile') + 1],
                                 {'q4': '/data/pack-qwen4', 'q4xl': '/data/pack-q4xl'}[q] + '/expert-profile.poly.bin', q)
        # q8xl streams 62 GB from the SSD: the largest prompt batch poly takes (8192 is refused), and no
        # --lock-experts -- pinning 22 GiB made the first request after the load stall until the server gave up
        eighth = configs['q8xl']['args']
        self.assertEqual(eighth[eighth.index('--prompt-batch') + 1], '4096')
        self.assertNotIn('--lock-experts', eighth)

    def test_pictures(self):
        """Every model serves pictures through strata-vision, the CPU reader: strata-vision-hip has not run on an
        RDNA3 card, and the picture tower of PolyStrata's own needs CUDA or Metal. The Qwen engine is started with
        --vision for them; strata-poly has no such option and refuses it (its args end 2), reading a prompt's
        pictures whenever a request has them."""
        configs, _ = run_configs.build(CONFIG)
        for name, cfg in configs.items():
            vision = cfg['vision']
            self.assertEqual(vision['exe'], '/opt/strata/engine/strata-vision', name)
            self.assertFalse(vision['gpu'], name)
            self.assertEqual(vision['threads'], 8, name)
            self.assertEqual(vision['max_tokens'], 300, name)   # upstream's CPU setting
            # the projector and a model to read its vocabulary from (q3 reads q1's, so both are downloaded once),
            # both in a model folder
            self.assertTrue(vision['mmproj'].startswith('/data/model-'), name)
            self.assertTrue(vision['model'].startswith('/data/model-'), name)
        for name in ('inkling', 'q4', 'q4xl', 'q8xl'):
            self.assertNotIn('--vision', configs[name]['args'], name)

    def test_the_projectors_are_downloaded(self):
        """The projector a model's picture reader names is one the initializer downloads: it is named by that model's
        config/model-<name>.json, as vision_file or a sources entry, and lands in the folder the run config reads it
        from (/data/model-<name>/<file>; q3 reads the q1 folder)."""
        configs, _ = run_configs.build(CONFIG)
        for name, cfg in configs.items():
            mmproj = Path(cfg['vision']['mmproj'])
            model = json.loads((CONFIG / f'model-{mmproj.parts[2].removeprefix("model-")}.json').read_text())
            self.assertIn(mmproj.name, [init.local_name(model, f) for f in init.model_files(model)], name)

    def test_merge(self):
        common = {'backend': 'hip', 'models': {}, 'switch_on_request': True, 'cwd': '/w'}
        self.assertEqual(run_configs.merge(common, {'exe': 'b', 'engine': {'y': 3}, 'cwd': '/x'}),
                         {'backend': 'hip', 'switch_on_request': True, 'cwd': '/x', 'exe': 'b', 'engine': {'y': 3}})

    def test_idle_unload_is_the_servers(self):
        """idle_unload_s in server.json reaches every model's run config."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'server.json').write_text(json.dumps({'cwd': '/w', 'idle_unload_s': 900,
                                                               'models': {'a': 'server-a.json', 'b': 'server-b.json'}}))
            for m in 'ab':
                (Path(tmp) / f'server-{m}.json').write_text(json.dumps({'exe': m}))
            configs, _ = run_configs.build(Path(tmp))
            self.assertEqual({n: c['idle_unload_s'] for n, c in configs.items()}, {'a': 900, 'b': 900})

    def test_server_json_is_model_agnostic(self):
        """A model's setting in server.json is refused: it belongs in the model's file."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'server.json').write_text(json.dumps({'cwd': '/w', 'models': {'a': 'server-a.json'},
                                                               'engine': {'kv': 'int8'}}))
            (Path(tmp) / 'server-a.json').write_text(json.dumps({'exe': 'x'}))
            with self.assertRaisesRegex(ValueError, 'engine belong in the models'):
                run_configs.build(Path(tmp))

    def test_write_replaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'strata-old.json').write_text('{}')
            paths = run_configs.write({'a': {'exe': 'x', 'args': []}}, Path(tmp))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ['strata-a.json'])
            self.assertEqual(json.loads(paths['a'].read_text())['exe'], 'x')

    def test_alone(self):
        configs, first = run_configs.build(CONFIG, 'inkling')
        self.assertEqual((list(configs), first), (['inkling'], 'inkling'))

    def test_model_files_have_one_shape(self):
        """server.json holds only the server's keys; every model file is the whole model: its names (model_name,
        display_name, aliases), engine, tokenizer (the one its pack's preparation writes), log, sampling and engine
        options as fields."""
        common = json.loads((CONFIG / 'server.json').read_text())
        self.assertLessEqual(set(common), run_configs.SERVER_KEYS | run_configs.OWN_KEYS)
        for name, file in common['models'].items():
            own = json.loads((CONFIG / file).read_text())
            self.assertLessEqual({'model_name', 'display_name', 'aliases', 'exe', 'tokenizer', 'log', 'sampling', 'engine'},
                                 set(own), name)
            # the pack folder a model's preparation writes (q1's is pack-q1, q4's pack-qwen4)
            self.assertRegex(own['tokenizer'], r'^/data/pack-[a-z0-9]+/tokenizer$', name)
            if name in ('q1', 'q3'):
                self.assertEqual(own['tokenizer'], f'/data/pack-{name}/tokenizer', name)
            self.assertNotIn('args', own, name)      # options as "engine" fields
            self.assertFalse(run_configs.SERVER_KEYS & set(own), name)   # server.json's
            if own.get('drafting') == 'dflash2':
                # PolyStrata's server writes the drafter's options and keeps only those pinned in user_args
                self.assertFalse({'draft', 'draft_model', 'draft_fallback', 'draft_conf', 'spec'} & set(own['engine']), name)
                self.assertIn('--draft-model', own['user_args'], name)

    def test_inkling_sampling(self):
        """Unsloth's recommended sampling for Inkling 2 Mini (unsloth.ai/docs/models/inkling-2-mini): temperature 1.0,
        top_p 1.0, top_k 0 (off), min_p 0.0. PolyStrata's server takes top_k 1..64 and sends 0 to the engine as 64."""
        configs, _ = run_configs.build(CONFIG)
        self.assertEqual(configs['inkling']['sampling'], {'temperature': 1.0, 'top_p': 1.0, 'top_k': 64, 'min_p': 0.0})

    def test_hipblaslt_tables(self):
        """A model's STRATA_HIPBLASLT_TUNING is a table in config/ (the volume at /config) that make tune writes from a
        shape file, and every shape file's table is named by a model: config/<arch>-hipblaslt-<version>-<shapes>.txt.
        Only the calibrated shapes name one (Inkling 2 Mini; the Qwen4 quants' shapes are not measured yet)."""
        configs, _ = run_configs.build(CONFIG)
        named = {}
        for name, cfg in configs.items():
            path = cfg.get('env', {}).get('STRATA_HIPBLASLT_TUNING')
            if path is None:
                continue
            self.assertTrue(path.startswith('/config/'), name)
            table = CONFIG / path.removeprefix('/config/')
            self.assertTrue(table.is_file(), f'{name}: {table}')
            self.assertEqual(table.read_text().splitlines()[1].split()[0], 'STRATA_HIPBLASLT_TUNING_V1', name)
            named[table.stem.rsplit('-', 1)[1]] = table
        shapes = sorted(p.stem for p in (CONFIG.parent / 'scripts' / 'hipblaslt-shapes').glob('*.txt'))
        self.assertEqual(sorted(named), shapes)
        self.assertEqual(sorted(named), ['inkling', 'qwen'])   # every shape file a model's tables come from
        for model in shapes:
            lines = [ln for ln in (CONFIG.parent / 'scripts' / 'hipblaslt-shapes' / f'{model}.txt').read_text().splitlines()
                     if ln.strip() and not ln.lstrip().startswith('#')]
            rows = [ln.split() for ln in named[model].read_text().splitlines()[2:] if ln.strip() and not ln.startswith('#')]
            # the table has a row for every shape (dtype,T,N,K,ldy -> dtype N K ldy T solution)
            self.assertEqual(sorted(tuple(ln.split(',')) for ln in lines),
                             sorted((r[0], r[4], r[1], r[2], r[3]) for r in rows), model)


if __name__ == '__main__':
    unittest.main()
