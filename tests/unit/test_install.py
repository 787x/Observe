"""No root or network. Linux transaction tests use real on-disk backups."""
import argparse
import importlib.util
import json
import re
import subprocess
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2]


class InstallTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('deployment', SOURCE/'deploy/install.py')
        self.d = d = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(d)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = base = Path(tmp.name)
        d.ROOT = base/'opt'
        d.MARK = d.ROOT/'.marker'
        d.CURRENT = d.ROOT/'current'
        d.RELEASES = d.ROOT/'releases'
        d.BACKUPS = d.ROOT/'backups'
        d.ETC = base/'etc'
        d.UNITS = base/'systemd'
        d.SITE = base/'nginx/observe.conf'
        self.args = argparse.Namespace(minimal=False, component=[], non_interactive=True, config=base/'config')
        self.args.config.write_text('',encoding='utf8')

    def prepare(self, number=1, **values):
        d = self.d
        self.args.config.write_text(d.env_text(values),encoding='utf8')
        c, state = d.configure(self.args,{})
        dest = d.RELEASES/str(number)
        shutil.copytree(SOURCE/'deploy/systemd',dest/'deploy/systemd')
        shutil.copytree(SOURCE/'deploy/nginx',dest/'deploy/nginx')
        d.prepare_files(dest,c,state)
        return dest,state

    def test_personal_settings_and_key_manifest(self):
        d=self.d
        dest,_=self.prepare(SECURITY_PROFILE='personal',LOG_UNITS='ssh.service',AI_NETWORKS='10.0.0.0/8')
        managed=dest/'managed'
        network=d.read_env(managed/'network.env')
        self.assertEqual(network['SECURITY_PROFILE'],'personal')
        self.assertEqual(network['WEB_PROFILE'],'1')
        self.assertEqual(d.read_env(managed/'runtime.env')['WEB_PROFILE'],'1')
        locked,_=self.prepare(2,WEB_PROFILE='0')
        self.assertEqual(d.read_env(locked/'managed/network.env')['WEB_PROFILE'],'0')
        self.assertEqual(network['LOG_UNITS'],'ssh.service')
        self.assertNotIn('AI_NETWORKS',network)
        self.assertIn('AI_NETWORKS',d.read_env(managed/'runtime.env'))
        for bad in [dict(SECURITY_PROFILE='bad'),dict(AI_RESPONSE_MIB='999'),dict(SSH_NETWORKS='bad')]:
            with self.assertRaises(ValueError):d.validate_policy(bad)
        key=self.base/'store-key'
        key.write_text('a'*64)
        manifest=self.base/'manifest'
        manifest.write_text(d.check_key(managed,self.base))
        key.write_text('b'*64)
        with self.assertRaises(ValueError):d.check_key(managed,self.base,manifest)

    def test_profiles(self):
        dest,state = self.prepare()
        unit=(dest/'managed/observe-v2.service').read_text(encoding='utf8')
        self.assertIn('observe-svcctl',unit)
        self.assertNotIn('nas-key',unit)
        self.assertFalse(state['site'])
        self.assertEqual(set(state['parts']),self.d.STANDARD)
        _,state=self.prepare(2,PROFILE='minimal')
        self.assertEqual(set(state['units']),{'observe.service','observe-v2.service'})
        _,state=self.prepare(3,PROFILE='custom',COMPONENTS='numeric')
        self.assertEqual(set(state['parts']),self.d.MIN|{'numeric'})

    @unittest.skipUnless(sys.platform=='linux','Linux file permissions')
    def test_repeat_and_add_component(self):
        d=self.d
        dest,state=self.prepare(PROFILE='minimal')
        local=dict(state,paths=[str(self.base/k) for k in d.USERS])
        with patch.object(shutil,'chown'):
            d.seed(local)
            password=self.base/'collector/password'
            original=password.read_bytes()
            self.assertGreater(len(original),24)
            self.assertEqual(password.stat().st_mode & 0o777,0o600)
            settings=self.base/'collector/settings.json'
            settings.write_text('{"days":60}')
            d.seed(local)
            self.assertEqual(password.read_bytes(),original)
            self.assertEqual(settings.read_text(),'{"days":60}')
        self.args.component=['svcctl']
        d.ETC.mkdir()
        shutil.copyfile(dest/'managed/observe.env',d.ETC/'observe.env')
        directories=dict(zip(state['paths'],local['paths']))
        with patch.object(d,'Path',side_effect=lambda p: Path(directories.get(p,p))):
            _,new=d.configure(self.args,state)
        self.assertEqual(set(new['parts']),d.MIN|{'svcctl'})

    def test_network(self):
        _,state=self.prepare(ACCESS='external',PUBLIC_ORIGIN='https://panel.example.org')
        self.assertFalse(state['site'])
        dest,state=self.prepare(2,ACCESS='private',PRIVATE_ORIGIN='http://10.1.2.3:3020')
        self.assertIn('listen 10.1.2.3:3020;', (dest/'managed/nginx.conf').read_text())
        dest,state=self.prepare(3,ACCESS='domain',PUBLIC_ORIGIN='https://panel.example.org',
                                ACME_EMAIL='ops@example.org',PLATFORM_PORT='14020')
        self.assertTrue(state['auto'])
        self.assertNotIn('[::]',(dest/'managed/nginx.conf').read_text())
        dual,_=self.prepare(99,ACCESS='domain',PUBLIC_ORIGIN='https://panel.example.org',
                            PUBLIC_IPV6='1',ACME_EMAIL='ops@example.org')
        self.assertIn('listen [::]:443 ssl;', (dual/'managed/nginx.conf').read_text())
        self.assertIn('observe-renew.timer',state['units'])
        site=(dest/'managed/nginx.conf').read_text()
        self.assertIn('127.0.0.1:14020',site)
        self.assertNotIn('default_server',site)
        self.assertNotIn('@',site)
        with self.assertRaises(ValueError):
            self.prepare(4,ACCESS='private',PRIVATE_ORIGIN='http://0.0.0.0:3020')
        with self.assertRaises(ValueError):
            self.prepare(5,PLATFORM_PORT='13010')
        with self.assertRaises(ValueError):
            self.prepare(6,DATA_DIR='/etc')

    def test_legacy_guard(self):
        d=self.d
        d.UNITS.mkdir()
        existing=d.UNITS/'observe.service'
        existing.write_text('original')
        with self.assertRaisesRegex(ValueError,'observe.service'):
            d.conflicts({},d.configure(self.args,{})[1])
        self.assertEqual(existing.read_text(),'original')
        self.assertFalse(d.ROOT.exists())

    def test_first_acme_failure_does_not_publish(self):
        d=self.d
        dest,state=self.prepare(ACCESS='domain',PUBLIC_ORIGIN='https://panel.example.org',
                                ACME_EMAIL='ops@example.org')
        config=d.read_env(dest/'managed/observe.env')
        with patch.object(d,'issue',side_effect=OSError('ACME offline')):
            with self.assertRaises(OSError):
                d.configure_tls(dest,config,state,{'mode':'local'})
            self.assertTrue(d.configure_tls(dest,config,state,{}))
        self.assertFalse(d.load(dest)['site'])
        self.assertFalse((dest/'managed/nginx.conf').exists())
        self.assertEqual(d.read_env(dest/'managed/runtime.env')['PUBLIC_ORIGIN'],'')
        self.assertEqual(d.read_env(dest/'managed/observe.env')['ACCESS'],'domain')

    @unittest.skipUnless(shutil.which('systemd-analyze'),'systemd required')
    def test_systemd_syntax(self):
        dest,state=self.prepare(ACCESS='domain',PUBLIC_ORIGIN='https://panel.example.org',
                                ACME_EMAIL='ops@example.org')
        directory=dest/'managed'
        # Verify dependencies and directives without installing privileged binaries.
        shutil.copyfile(SOURCE/'deploy/systemd/observe-runner.service',directory/'observe-runner.service')
        names=[*state['units'],'observe-runner.service']
        for name in names:
            p=directory/name
            content=p.read_text()
            self.assertNotRegex(content,'@[A-Z_]+@')
            p.write_text(re.sub(r'(?m)^ExecStart=\S+', 'ExecStart=/bin/true', content))
        subprocess.run(['systemd-analyze','verify',*[str(directory/n) for n in names]],check=True)

    @unittest.skipUnless(shutil.which('nginx') and shutil.which('openssl'),'Nginx and OpenSSL required')
    def test_nginx_syntax(self):
        cert=self.base/'cert.pem'
        key=self.base/'key.pem'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1',
                        '-subj','/CN=panel.example.org','-keyout',key,'-out',cert],
                       stderr=subprocess.PIPE,check=True)
        dest,state=self.prepare(ACCESS='domain',PUBLIC_ORIGIN='https://panel.example.org',
                                TLS_MODE='existing',TLS_CERT_PATH=str(cert),TLS_KEY_PATH=str(key))
        self.d.issue(self.d.read_env(dest/'managed/observe.env'),state)
        private,_=self.prepare(2,ACCESS='private',PRIVATE_ORIGIN='http://10.1.2.3:3020')
        config=self.base/'test.conf'
        for folder in (dest,private):
            site=folder/'managed/nginx.conf'
            site.write_text(site.read_text().replace('listen 80;', 'listen 127.0.0.1:28080;')
                            .replace('listen 443 ssl;', 'listen 127.0.0.1:28443 ssl;')
                            .replace('listen 10.1.2.3:3020;', 'listen 127.0.0.1:23020;'))
            config.write_text('pid nginx.pid; error_log stderr; events {} http { access_log off; '
                              'client_body_temp_path body; proxy_temp_path proxy; fastcgi_temp_path fcgi; '
                              'scgi_temp_path scgi; uwsgi_temp_path uwsgi; include '+str(folder/'managed/nginx.conf')+'; }')
            subprocess.run(['nginx','-t','-p',str(self.base)+'/', '-e','stderr','-c',config],check=True)

    @unittest.skipUnless(sys.platform=='linux','Linux file operations')
    def test_failed_upgrade_and_manual_rollback(self):
        d=self.d
        paths=[str(self.base/name) for name in d.USERS]
        for path in paths:
            Path(path).mkdir()
        d.BACKUPS.mkdir(parents=True)
        (d.ETC/'credentials').mkdir(parents=True)
        (d.ETC/'credentials/store-key').write_text('a'*64)
        password=Path(paths[0])/'password'
        password.write_text('preserve')
        db=Path(paths[1])/'platform.db'
        db.write_bytes(b'original')
        def stage(i):
            dest,state=self.prepare(i,PROFILE='standard' if i==2 else 'minimal')
            state['paths']=paths
            d.write(dest/'managed/state.json',json.dumps(state))
            return dest
        prev=stage(1)
        d.CURRENT.symlink_to(prev)
        real=d.run
        def fake_run(*args,**kwargs):
            if args[0]=='cp':
                return real(*args,**kwargs)
            self.assertEqual(args[0],'systemctl')
        def health(state,config):
            if d.CURRENT.resolve().name=='2':
                (d.ETC/'credentials/store-key').write_text('b'*64)
                db.write_bytes(b'changed')
                raise ValueError('simulated failure')
        with patch.object(d,'run',fake_run),patch.object(d,'health',health),patch.object(d,'seed'):
            with self.assertRaisesRegex(ValueError,'simulated failure'):
                d.transaction(stage(2),prev)
            self.assertEqual(d.CURRENT.resolve(),prev)
            self.assertEqual(db.read_bytes(),b'original')
            self.assertEqual((d.ETC/'credentials/store-key').read_text(),'a'*64)
            for i in range(3,8):
                dest=stage(i)
                d.transaction(dest,prev)
                db.write_bytes(str(i).encode())
                prev=dest
                d.prune()
            self.assertEqual(len(list(d.RELEASES.iterdir())),4)
            self.assertEqual(len(list(d.BACKUPS.iterdir())),3)
            backup=max(d.BACKUPS.iterdir())
            d.transaction(d.RELEASES/'6',prev,backup)
            self.assertEqual(db.read_bytes(),b'6')
            self.assertEqual(password.read_text(),'preserve')
            d.prune()
            for version in ('5','4'):
                backup=d.rollback_candidates(d.CURRENT.resolve())[0]
                self.assertEqual((backup/'release').read_text(),version)
                d.transaction(d.RELEASES/version,d.CURRENT.resolve(),backup)
                d.prune()
            self.assertFalse(d.rollback_candidates(d.CURRENT.resolve()))

    @unittest.skipUnless(sys.platform=='linux','Linux filesystem transactions')
    def test_failure_before_reload_then_retry(self):
        d=self.d
        paths=[str(self.base/k) for k in d.USERS]
        d.BACKUPS.mkdir(parents=True)
        (d.ETC/'credentials').mkdir(parents=True)
        prev,old=self.prepare(PROFILE='custom',COMPONENTS='collector')
        target,new=self.prepare(2,PROFILE='standard')
        for release,state in ((prev,old),(target,new)):
            state['paths']=paths
            d.write(release/'managed/state.json',json.dumps(state))
        real=d.run
        real_process=subprocess.run
        failed=False
        def simulate(*args,**kwargs):
            nonlocal failed
            if args[0]=='cp':return real(*args,**kwargs)
            if args[1]=='daemon-reload' and not failed:
                failed=True
                raise ValueError('reload failure')
            if args[1:3]==('stop','observe-v2.service') and failed:
                raise subprocess.CalledProcessError(5,args)
        with patch.object(shutil,'chown'),patch.object(d,'run',simulate),patch.object(d,'health'),\
             patch.object(subprocess,'run') as proc:
            def dispatch(cmd,**kwargs):
                if cmd[:2]==['systemctl','is-active']:
                    return subprocess.CompletedProcess(cmd,3,'inactive')
                return real_process(cmd,**kwargs)
            proc.side_effect=dispatch
            d.seed(old)
            d.CURRENT.symlink_to(prev)
            with self.assertRaisesRegex(ValueError,'reload failure'):
                d.transaction(target,prev)
            self.assertFalse(Path(paths[1]).exists())
            self.assertEqual(d.CURRENT.resolve(),prev)
            d.transaction(target,prev)
            self.assertTrue(Path(paths[1]).is_dir())
            self.assertEqual(d.CURRENT.resolve(),target)


if __name__=='__main__':
    unittest.main()
