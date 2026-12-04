import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('model_init', Path(__file__).parents[1] / 'scripts/model-init.py')
init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init)


class PreparationTests(unittest.TestCase):
    def response(self, content, status=200, headers=None):
        result = Mock(status_code=status, headers=headers or {})
        result.__enter__ = Mock(return_value=result)
        result.__exit__ = Mock(return_value=False)
        result.iter_content.return_value = [content]
        return result

    def test_resume_checks_hash_before_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'model.gguf'
            dst.with_suffix('.gguf.partial').write_bytes(b'abc')
            session = Mock()
            session.get.return_value = self.response(b'def', 206, {'Content-Range': 'bytes 3-5/6'})
            init.download(session, 'https://example.com/model', dst, 6, hashlib.sha256(b'abcdef').hexdigest())
            self.assertEqual(dst.read_bytes(), b'abcdef')
            self.assertEqual(session.get.call_args.kwargs['headers'], {'Range': 'bytes=3-'})

    def test_ignored_range_preserves_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'model.gguf'
            part = dst.with_suffix('.gguf.partial')
            part.write_bytes(b'abc')
            session = Mock()
            session.get.return_value = self.response(b'abcdef')
            with self.assertRaisesRegex(RuntimeError, 'resume range'):
                init.download(session, 'https://example.com/model', dst, 6, 'unused')
            self.assertEqual(part.read_bytes(), b'abc')
            self.assertFalse(dst.exists())

    def test_corrupt_download_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'model.gguf'
            session = Mock()
            session.get.return_value = self.response(b'wrong')
            with self.assertRaisesRegex(RuntimeError, 'verification'):
                init.download(session, 'https://example.com/model', dst, 5, hashlib.sha256(b'right').hexdigest())
            self.assertFalse(dst.exists())

    @patch.dict(os.environ, {'STRATA_VERIFY_EXISTING': '1'})
    def test_existing_file_is_verified_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'model.gguf'
            dst.write_bytes(b'wrong')
            session = Mock()
            with self.assertRaisesRegex(RuntimeError, 'verification'):
                init.download(session, 'https://example.com/model', dst, 5, hashlib.sha256(b'right').hexdigest())
            session.get.assert_not_called()

    def test_existing_file_skips_checksum_by_default(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            dst = Path(tmp) / 'model.gguf'
            dst.write_bytes(b'wrong')
            session = Mock()
            with patch.object(init, 'digest') as digest:
                init.download(session, 'https://example.com/model', dst, 5, 'unused')
            digest.assert_not_called()
            session.get.assert_not_called()

    @patch.dict(os.environ, {'STRATA_VERIFY_EXISTING': '0'})
    def test_existing_file_with_wrong_size_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / 'model.gguf'
            dst.write_bytes(b'short')
            session = Mock()
            with self.assertRaisesRegex(RuntimeError, 'verification'):
                init.download(session, 'https://example.com/model', dst, 6, 'unused')
            session.get.assert_not_called()

    def test_variants_are_prepared_with_their_own_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'server.json').write_text(json.dumps({'models': {'q2': 'server-q2.json', 'q3': 'server-q3.json'}}))
            (root / 'server-coder.json').write_text(json.dumps({'exe': 'x'}))

            def path(kind, model):
                return root / (f'{kind}.json' if model == 'qwen' else f'{kind}-{model}.json')
            with patch.object(init, 'config_path', path):
                self.assertEqual(init.models_to_prepare('qwen'),
                                 [(root / 'model-q2.json', '-q2'), (root / 'model-q3.json', '-q3')])
                self.assertEqual(init.models_to_prepare('coder'), [(root / 'model-coder.json', '-coder')])

    def test_variants_of_one_model_share_its_download(self):
        """Variants whose pack is one model's (/data/pack-q3s) prepare that model once, under its own name."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'server.json').write_text(json.dumps({'models': {
                'q2': 'server-q2.json', 'q3s-slow': 'server-q3s-slow.json', 'q3s-fast': 'server-q3s-fast.json',
                'raw': 'server-raw.json'}}))
            for kind in ('slow', 'fast'):
                (root / f'server-q3s-{kind}.json').write_text(json.dumps({'engine': {'pack': '/data/pack-q3s'}}))
            (root / 'server-raw.json').write_text(json.dumps({'args': ['--pack', '/data/pack-q4']}))

            def path(kind, model):
                return root / (f'{kind}.json' if model == 'qwen' else f'{kind}-{model}.json')
            with patch.object(init, 'config_path', path):
                self.assertEqual(init.models_to_prepare('qwen'),
                                 [(root / 'model-q2.json', '-q2'), (root / 'model-q3s.json', '-q3s'),
                                  (root / 'model-q4.json', '-q4')])

    def test_generic_repository_resolves_revision_and_reuses_preparation(self):
        for files in (['single.gguf'], ['q/part1.gguf', 'q/part2.gguf', 'q/part3.gguf']):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                cfg = {'repository': 'someone/arbitrary-model', 'files': files,
                       'vision_file': 'custom-projector.gguf'}
                sha = 'a' * 40
                session = Mock()
                session.get.return_value.json.return_value = {
                    'sha': sha, 'siblings': [
                        {'rfilename': f, 'lfs': {'size': 3, 'sha256': 'hash'}}
                        for f in files + [cfg['vision_file']]]}
                def downloaded(session, url, target, size, checksum):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b'abc')
                with patch.object(init, 'DATA', Path(tmp)), patch.object(init, 'download', side_effect=downloaded) as download, patch.object(init, 'tool') as tool:
                    init.initialize(cfg, session)
                    self.assertEqual(download.call_count, len(files) + 1)
                    for call in download.call_args_list:
                        self.assertIn('/resolve/' + sha + '/', call.args[1])
                    tool.assert_not_called()
                    self.assertTrue((Path(tmp) / 'model' / Path(files[0]).name).exists())
                    self.assertTrue((Path(tmp) / 'pack' / '.complete').exists())

    def test_preparation_is_explicit_and_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, pack = Path(tmp) / 'model', Path(tmp) / 'pack'
            cfg = {'files': ['nested/model.gguf'], 'prepare': [
                ['custom.py', '--input', '{first_file}', '--out', '{pack}']]}
            with patch.object(init, 'tool') as tool:
                init.prepare(cfg, folder, pack)
                init.prepare(cfg, folder, pack)
                tool.assert_called_once_with('custom.py', '--input', str(folder / 'model.gguf'), '--out', str(pack))

    def test_preparation_changes_reuse_original_download_directory(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(init, 'DATA', Path(tmp)):
            cfg = {'repository': 'owner/model', 'revision': 'a' * 40,
                   'files': ['q/model.gguf']}
            identity = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:16]
            folder = Path(tmp) / 'models' / identity
            folder.mkdir(parents=True)
            (folder / 'model.gguf').write_bytes(b'abc')
            session = Mock()
            session.get.return_value.json.return_value = {
                'sha': cfg['revision'], 'siblings': [{'rfilename': 'q/model.gguf',
                    'lfs': {'size': 3, 'sha256': hashlib.sha256(b'abc').hexdigest()}}]}
            with patch.object(init, 'tool') as tool, patch.dict(os.environ, {'STRATA_VERIFY_EXISTING': '0'}):
                init.initialize(cfg, session)
                original_pack = (Path(tmp) / 'pack').resolve()
                init.initialize({**cfg, 'prepare': [['custom.py']]}, session)
            # Only metadata requests: no file GETs, even after preparation changes.
            self.assertEqual(session.get.call_count, 2)
            self.assertEqual((Path(tmp) / 'model').resolve(), folder)
            self.assertNotEqual((Path(tmp) / 'pack').resolve(), original_pack)
            tool.assert_called_once_with('custom.py')

    def test_old_cache_file_reused_only_with_matching_checksum_and_size(self):
        for checksum, content, reused in [('expected', b'abc', True),
                                           ('different', b'abc', False),
                                           ('expected', b'ab', False)]:
            with self.subTest(checksum=checksum, content=content), tempfile.TemporaryDirectory() as tmp, patch.object(init, 'DATA', Path(tmp)):
                old = Path(tmp) / 'models' / 'old-config-hash'
                old.mkdir(parents=True)
                source = old / 'model.gguf'
                source.write_bytes(content)
                (old / 'manifest.json').write_text(json.dumps({'siblings': [
                    {'rfilename': 'q/model.gguf', 'lfs': {'sha256': checksum}}]}))
                target = Path(tmp) / 'models' / 'stable-hash' / 'model.gguf'
                init.reuse_cached_file(target, 'q/model.gguf', {'sha256': 'expected', 'size': 3})
                self.assertEqual(target.exists(), reused)
                if reused:
                    self.assertEqual(target.stat().st_ino, source.stat().st_ino)

    def test_cache_file_reused_under_another_name(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(init, 'DATA', Path(tmp)):
            old = Path(tmp) / 'models' / 'q2'
            old.mkdir(parents=True)
            source = old / 'Q2_0-00002.gguf'
            source.write_bytes(b'abc')
            (old / 'manifest.json').write_text(json.dumps({'siblings': [
                {'rfilename': 'Q2_0/Q2_0-00002.gguf', 'lfs': {'sha256': 'expected'}},
                {'rfilename': 'IQ3_XXS/IQ3_XXS-00002.gguf', 'lfs': {'sha256': 'expected'}}]}))
            target = Path(tmp) / 'models' / 'coder' / 'IQ1_M-00002.gguf'
            init.reuse_cached_file(target, 'IQ1_M/IQ1_M-00002.gguf', {'sha256': 'expected', 'size': 3})
            self.assertEqual(target.stat().st_ino, source.stat().st_ino)

    @patch.dict(os.environ, {'STRATA_VERIFY_EXISTING': '1'})
    def test_recovered_cache_file_still_obeys_verification_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(init, 'DATA', Path(tmp)):
            old = Path(tmp) / 'models' / 'old'
            old.mkdir(parents=True)
            (old / 'model.gguf').write_bytes(b'bad')
            expected = hashlib.sha256(b'abc').hexdigest()
            (old / 'manifest.json').write_text(json.dumps({'siblings': [
                {'rfilename': 'model.gguf', 'lfs': {'sha256': expected}}]}))
            target = Path(tmp) / 'models' / 'new' / 'model.gguf'
            init.reuse_cached_file(target, 'model.gguf', {'sha256': expected, 'size': 3})
            with self.assertRaisesRegex(RuntimeError, 'verification'):
                init.download(Mock(), 'unused', target, 3, expected)

    def test_failed_preparation_is_not_marked_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / 'pack'
            with patch.object(init, 'tool', side_effect=RuntimeError('failed')):
                with self.assertRaises(RuntimeError):
                    init.prepare({'files': ['model.gguf'], 'prepare': [['custom.py']]}, Path(tmp), pack)
            self.assertFalse((pack / '.complete').exists())

    def test_invalid_file_lists_are_rejected(self):
        for files in ([], ['../model.gguf'], ['/model.gguf'], ['a/m.gguf', 'b/m.gguf'], ['manifest.json'], ['m.gguf.partial']):
            with self.subTest(files=files), self.assertRaises(ValueError):
                init.model_files({'files': files})

    def test_source_files_share_the_basename_checks(self):
        with self.assertRaises(ValueError):
            init.model_files({'files': ['m.gguf'], 'sources': [{'repository': 'o/r', 'files': ['q/m.gguf']}]})
        with self.assertRaises(ValueError):
            init.model_files({'files': ['m.gguf'], 'sources': [{'repository': 'o/r', 'files': []}]})

    def test_sources_download_into_the_model_folder_at_their_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {'repository': 'owner/model', 'files': ['m.gguf'],
                   'sources': [{'repository': 'other/drafter', 'revision': 'b' * 40, 'files': ['sub/d.gguf']}]}
            def metadata(url, **kwargs):
                sha, name = ('b' * 40, 'sub/d.gguf') if 'other/drafter' in url else ('a' * 40, 'm.gguf')
                result = Mock()
                result.json.return_value = {'sha': sha, 'siblings': [{'rfilename': name, 'lfs': {'size': 3, 'sha256': 'h'}}]}
                return result
            session = Mock()
            session.get.side_effect = metadata
            def downloaded(session, url, target, size, checksum):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'abc')
            with patch.object(init, 'DATA', Path(tmp)), patch.object(init, 'download', side_effect=downloaded) as download:
                init.initialize(cfg, session, '-ds')
            urls = [call.args[1] for call in download.call_args_list]
            self.assertEqual(urls, ['https://huggingface.co/owner/model/resolve/' + 'a' * 40 + '/m.gguf',
                                    'https://huggingface.co/other/drafter/resolve/' + 'b' * 40 + '/sub/d.gguf'])
            # another model's links leave the default model's alone
            self.assertTrue((Path(tmp) / 'model-ds' / 'd.gguf').exists())
            self.assertTrue((Path(tmp) / 'pack-ds' / '.complete').exists())
            self.assertFalse((Path(tmp) / 'model').exists() or (Path(tmp) / 'pack').exists())

    def test_a_projector_costs_neither_the_download_nor_the_pack(self):
        """vision_file is in neither cache identity (no preparation step reads it, and it lands beside the model's own
        files), so adding a projector to a model that is already downloaded fetches the projector and nothing else:
        the same model folder, the same pack with its .complete and its prepared tokenizer."""
        with tempfile.TemporaryDirectory() as tmp:
            sha = 'a' * 40
            session = Mock()
            session.get.return_value.json.return_value = {'sha': sha, 'siblings': [
                {'rfilename': f, 'lfs': {'size': 3, 'sha256': 'h'}} for f in ('m.gguf', 'mmproj-F16.gguf')]}
            got = []

            def fetched(session, url, target, size, checksum):
                # download(), less its checksum: an existing file of the pinned size is reused, not fetched again
                if target.exists() and target.stat().st_size == size:
                    return
                got.append(url.rsplit('/', 1)[1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'abc')
            with patch.object(init, 'DATA', Path(tmp)), \
                    patch.object(init, 'download', side_effect=fetched), patch.object(init, 'tool'):
                init.initialize({'repository': 'o/m', 'files': ['m.gguf']}, session, '-m')
                folder, pack = (Path(tmp) / 'model-m').resolve(), (Path(tmp) / 'pack-m').resolve()
                got.clear()
                init.initialize({'repository': 'o/m', 'files': ['m.gguf'], 'vision_file': 'mmproj-F16.gguf'},
                                session, '-m')
            self.assertEqual((Path(tmp) / 'model-m').resolve(), folder)
            self.assertEqual((Path(tmp) / 'pack-m').resolve(), pack)
            self.assertEqual(got, ['mmproj-F16.gguf'])
            self.assertTrue((folder / 'mmproj-F16.gguf').is_file())
            self.assertTrue((pack / '.complete').is_file())

    def test_tools_may_be_in_subfolders_but_not_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(init, 'tool') as tool:
                init.prepare({'files': ['m.gguf'], 'prepare': [['dsv41/pack_gguf.py']]}, Path(tmp), Path(tmp) / 'p1')
                tool.assert_called_once_with('dsv41/pack_gguf.py')
                for name in ('../evil.py', '/tmp/evil.py', 'dsv41/run.sh'):
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        init.prepare({'files': ['m.gguf'], 'prepare': [[name]]}, Path(tmp), Path(tmp) / name.replace('/', '_'))

    def test_model_selection_picks_the_config_pair(self):
        self.assertEqual(init.config_path('model', 'qwen'), Path('/config/model.json'))
        self.assertEqual(init.config_path('model', 'coder'), Path('/config/model-coder.json'))
        for bad in ('', '../x', 'Deep', 'a/b'):
            with self.subTest(model=bad), self.assertRaises(SystemExit):
                init.config_path('server', bad)

    def test_git_blob_id_is_git_hash_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'chat_template.jinja'
            f.write_bytes(b'hello\n')
            self.assertEqual(init.git_blob_id(f), 'ce013625030ba8dba906f756967f9e9ca394464a')   # git hash-object

    def test_file_outside_lfs_is_checked_by_its_blob_id(self):
        """A small file Hugging Face keeps outside LFS (a chat template) is pinned by its git blob id and size."""
        blob = 'ce013625030ba8dba906f756967f9e9ca394464a'
        with tempfile.TemporaryDirectory() as tmp:
            session = Mock()
            session.get.return_value = self.response(b'hello\n')
            metadata = {'sha': 'a' * 40, 'siblings': [{'rfilename': 't.jinja', 'blobId': blob, 'size': 6}]}
            init.fetch(session, 'owner/model', metadata, ['t.jinja'], Path(tmp))
            self.assertEqual((Path(tmp) / 't.jinja').read_bytes(), b'hello\n')
            session.get.return_value = self.response(b'hellO\n')
            with self.assertRaisesRegex(RuntimeError, 'verification'):
                init.fetch(session, 'owner/model', {**metadata, 'siblings': [{**metadata['siblings'][0], 'rfilename': 'u.jinja'}]},
                           ['u.jinja'], Path(tmp))
            self.assertFalse((Path(tmp) / 'u.jinja').exists())
            with self.assertRaisesRegex(ValueError, 'git blob'):
                init.fetch(session, 'owner/model', {'sha': 'a' * 40, 'siblings': [{'rfilename': 'v.jinja'}]}, ['v.jinja'],
                           Path(tmp))

    def test_inkling_configs_agree(self):
        """config/model-inkling.json downloads what config/server-inkling.json starts: the GGUF under its local name in
        the model folder (/data/model-inkling) and the tokenizer the preparation writes (/data/pack-inkling)."""
        config = Path(__file__).parents[1] / 'config'
        model = json.loads((config / 'model-inkling.json').read_text())
        server = json.loads((config / 'server-inkling.json').read_text())
        names = {init.local_name(model, f) for f in init.model_files(model)}
        gguf = Path(server['engine']['model'])
        self.assertEqual(gguf.parent, Path('/data/model-inkling'))
        self.assertIn(gguf.name, names)
        self.assertTrue(gguf.name.endswith('.gguf'))
        self.assertEqual(server['tokenizer'], '/data/pack-inkling/tokenizer')
        self.assertIn('{pack}', model['prepare'][0])
        self.assertEqual(init.config_path('model', 'inkling'), Path('/config/model-inkling.json'))
        # its picture reader reads Unsloth's projector from the same folder, downloaded as vision_file
        mmproj = Path(server['vision']['mmproj'])
        self.assertEqual(mmproj.parent, Path('/data/model-inkling'))
        self.assertEqual(mmproj.name, model['vision_file'])
        self.assertIn(mmproj.name, names)

    def test_rename(self):
        cfg = {'files': ['dir/a.gguf_file', 'b.gguf'], 'rename': {'dir/a.gguf_file': 'a.gguf'}}
        init.model_files(cfg)
        self.assertEqual(init.local_name(cfg, 'dir/a.gguf_file'), 'a.gguf')
        self.assertEqual(init.local_name(cfg, 'b.gguf'), 'b.gguf')
        for bad in ({'x.gguf': 'a.gguf'}, {'dir/a.gguf_file': 'sub/a.gguf'}, {'dir/a.gguf_file': 'b.gguf'}):
            with self.assertRaises(ValueError):
                init.model_files({**cfg, 'rename': bad})


if __name__ == '__main__':
    unittest.main()
