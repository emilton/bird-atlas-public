"""Packages must not publish a stale or concurrently changing native build."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import build_cache
import build_native
import stage
import package as native_package


class BuildProvenanceTests(unittest.TestCase):
    def fixture(self, root):
        build = root/'current'
        build.mkdir()
        for name in ('birdnet-go', 'replay.test'):
            (build/name).write_bytes(name.encode())
        expected = {'source': {'commit': 'reviewed', 'dirty': True, 'changes_sha256': 'reviewed-diff'}}
        meta = {**expected, 'target': 'linux-arm64',
                'binaries': {n: stage.digest(build/n) for n in ('birdnet-go','replay.test')}}
        (build/'build.json').write_text(json.dumps(meta))
        return build, expected, meta

    def test_wrong_checkout_rejected_before_any_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); build, expected, meta = self.fixture(root)
            wrong = {'source': {**expected['source'], 'changes_sha256': 'later-source'}}
            with patch.object(stage, 'LAB', root), patch.object(stage, 'build_inputs', return_value=wrong), \
                    patch.object(stage, '_stage') as copy:
                with self.assertRaisesRegex(ValueError, 'source'):
                    stage.stage('linux-arm64', root/'out', build=build)
                copy.assert_not_called()

    def test_explicit_build_cannot_mask_target_or_overlay_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            build, expected, meta = self.fixture(Path(temporary))
            with self.assertRaisesRegex(ValueError, 'target'):
                build_cache.checked_metadata(build, 'darwin-arm64', expected)
            with self.assertRaisesRegex(ValueError, 'replay_sha256'):
                build_cache.checked_metadata(build, 'linux-arm64', {**expected, 'replay_sha256': 'new-overlay'})

    def test_input_drift_rejected_after_staging_before_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); build, expected, meta = self.fixture(root)
            with patch.object(stage, 'LAB', root), \
                    patch.object(stage, 'build_inputs', side_effect=[expected, {'source': 'changed'}]), \
                    patch.object(stage, '_stage'):
                with self.assertRaisesRegex(ValueError, 'changed during packaging'):
                    stage.stage('linux-arm64', root/'out', build=build)

    def test_corrupt_copy_rejected_even_when_cache_is_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); build, expected, meta=self.fixture(root)
            out=root/'out'
            def stage_bad(*args):
                (out/'bin').mkdir(parents=True)
                (out/'bin/birdnet-go').write_bytes(b'partial copy')
                (out/'bin/replay.test').write_bytes(b'replay.test')
            with patch.object(stage,'LAB',root), patch.object(stage,'build_inputs',return_value=expected), \
                    patch.object(stage,'_stage',side_effect=stage_bad):
                with self.assertRaisesRegex(ValueError,'Native binary changed'):
                    stage.stage('linux-arm64',out,build=build)

    def test_cache_selection_resolved_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); build, expected, meta=self.fixture(root)
            selected=root/'selected'; selected.symlink_to(build)
            later=root/'later'; later.mkdir()
            out=root/'out'
            def switch_during_stage(target,dest,ffmpeg,resolved,fixtures,metadata):
                self.assertEqual(resolved,build.resolve())
                selected.unlink();selected.symlink_to(later)
                (dest/'bin').mkdir(parents=True)
                for name in metadata['binaries']:
                    (dest/'bin'/name).write_bytes((resolved/name).read_bytes())
            with patch.object(stage,'LAB',root),patch.object(stage,'build_inputs',return_value=expected), \
                    patch.object(stage,'_stage',side_effect=switch_during_stage):
                stage.stage('linux-arm64',out,build=selected)

    def test_exclusive_writer_blocks_other_process_reader_without_hanging(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            code=('import build_cache,sys; '\
                  '\ntry:\n with build_cache.cache_lock(sys.argv[1],timeout=.1): pass'\
                  '\nexcept TimeoutError: sys.exit(23)')
            with build_cache.cache_lock(root,exclusive=True):
                result=subprocess.run([sys.executable,'-B','-c',code,str(root)],
                                      cwd=Path(__file__).parent,timeout=3,capture_output=True)
            self.assertEqual(result.returncode,23,result.stderr.decode())
            with build_cache.cache_lock(root,timeout=.1):
                pass

    def test_overlay_edit_during_build_cannot_be_stamped_as_compiled_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);repo=root/'repo';dest=root/'candidate'
            config=repo/'internal/api/config.go';config.parent.mkdir(parents=True)
            config.write_text('cfg.Host = "" // Bind to all interfaces (0.0.0.0)')
            (root/'replay_test.go').write_text('original replay')
            (root/'hour_sweep_test.go').write_text('original hour sweep')
            calls=[]
            def fake_compile(args, **kwargs):
                output=Path(args[args.index('-o')+1]);output.write_bytes(b'fake compiled artifact')
                calls.append(output)
                if len(calls)==1:(root/'replay_test.go').write_text('edited during compilation')
            with patch.object(build_native,'LAB',root), \
                    patch.object(build_native.lab,'source_info',return_value={'commit':'reviewed','dirty':False}), \
                    patch.object(build_native.lab,'target',return_value='darwin-arm64'), \
                    patch.object(build_native.lab,'sdk_dir',return_value=root/'sdk'), \
                    patch.object(build_native.lab,'runtime_version',return_value='test'), \
                    patch.object(build_native.subprocess,'run',side_effect=fake_compile):
                with self.assertRaisesRegex(ValueError,'overlay changed during compilation'):
                    build_native.build(repo,dest,'darwin-arm64')
            self.assertEqual(len(calls),2)
            self.assertFalse((dest/'build.json').exists())
            frozen=json.loads((root/'.cache/pi-build/overlay-darwin-arm64.json').read_text())
            sources=list(frozen['Replace'].values())
            self.assertIn('original replay',[Path(p).read_text() for p in sources])

    def test_build_refuses_to_overwrite_existing_verified_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);dest=root/'verified';dest.mkdir()
            (dest/'birdnet-go').write_bytes(b'keep verified engine')
            with patch.object(build_native,'LAB',root),patch.object(build_native.subprocess,'run') as compiler:
                with self.assertRaisesRegex(ValueError,'new empty directory'):
                    build_native.build(root/'repo',dest,'darwin-arm64')
                compiler.assert_not_called()
            self.assertEqual((dest/'birdnet-go').read_bytes(),b'keep verified engine')

    def test_concurrent_publishers_cannot_mix_archive_and_sidecars(self):
        with tempfile.TemporaryDirectory() as temporary:
            output=Path(temporary)/'kit.tar.gz'
            first_archive=threading.Event();release_first=threading.Event()
            second_started=threading.Event();second_staged=threading.Event();errors=[]
            original_write=Path.write_text
            def fake_stage(target,dest,*args,**kwargs):
                version=threading.current_thread().name
                if version=='B':second_staged.set()
                dest.mkdir(parents=True)
                (dest/'payload').write_bytes(version.encode())
                (dest/'build.json').write_text(json.dumps({'source':{'commit':version}}))
                checks={n:stage.digest(dest/n) for n in ('payload','build.json')}
                (dest/'SHA256SUMS').write_text(''.join(h+'  '+n+'\n' for n,h in checks.items()))
            def pause_after_archive(path,text,*args,**kwargs):
                if path==output.with_suffix(output.suffix+'.sha256') and threading.current_thread().name=='A':
                    first_archive.set()
                    if not release_first.wait(3):raise RuntimeError('Test publisher not released')
                return original_write(path,text,*args,**kwargs)
            def publish():
                if threading.current_thread().name=='B':second_started.set()
                try:native_package.build(output,ffmpeg='fixture-stage-only')
                except Exception as error:errors.append(error)
            a=threading.Thread(target=publish,name='A');b=threading.Thread(target=publish,name='B')
            with patch.object(native_package.stage,'stage',side_effect=fake_stage), \
                    patch.object(Path,'write_text',pause_after_archive):
                a.start()
                try:
                    self.assertTrue(first_archive.wait(2),'A must reach actual archive publication')
                    b.start();self.assertTrue(second_started.wait(1))
                    self.assertFalse(second_staged.wait(.2),'B must wait through A sidecar publication')
                finally:
                    release_first.set();a.join(4)
                    if b.ident is not None:b.join(4)
            self.assertFalse(a.is_alive() or b.is_alive())
            self.assertEqual(errors,[])
            checksum=stage.digest(output)
            self.assertEqual(output.with_suffix(output.suffix+'.sha256').read_text().split()[0],checksum)
            manifest=json.loads(output.with_suffix(output.suffix+'.manifest.json').read_text())
            self.assertEqual(manifest['sha256'],checksum)
            self.assertEqual(manifest['build']['source']['commit'],'B')


if __name__=='__main__': unittest.main()
