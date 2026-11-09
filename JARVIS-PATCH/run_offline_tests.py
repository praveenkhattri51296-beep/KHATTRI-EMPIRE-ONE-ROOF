#!/usr/bin/env python3
"""One-command isolated integration tests. NO real Google requests or user DB.

Requires Python psycopg v3 and PostgreSQL binaries already installed. Creates a
new disposable local Unix-socket-only database using a private /tmp directory;
never accepts a DSN. Test database is destroyed after the run. Test fixtures only.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent

def main():
    if os.name != 'posix' or not Path('/tmp').is_dir():
        print('BLOCKED: sandbox PostgreSQL harness requires Unix and /tmp')
        return 2
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        print('BLOCKED: do not run PostgreSQL test harness as root')
        return 2
    try:
        import psycopg  # noqa: F401
        pg_config = shutil.which('pg_config')
        if not pg_config: raise RuntimeError('pg_config missing')
        bindir = Path(subprocess.check_output([pg_config, '--bindir'], text=True).strip())
        initdb, pg_ctl = bindir / 'initdb', bindir / 'pg_ctl'
        if not initdb.is_file() or not pg_ctl.is_file(): raise RuntimeError('PostgreSQL binaries missing')
    except (ImportError, RuntimeError, subprocess.SubprocessError, OSError):
        print('BLOCKED: install psycopg v3 and local PostgreSQL binaries for the sandbox tests')
        return 2

    with tempfile.TemporaryDirectory(prefix='jarvis-offline-', dir='/tmp') as tmp:
        base = Path(tmp); data = base / 'data'; sock = base / 'sock'; sock.mkdir(mode=0o700)
        log = base / 'postgres.log'
        # Unique directory, no credentials, no TCP, no user data.
        try:
            subprocess.run([str(initdb), '-D', str(data), '--auth=trust', '--no-locale', '--encoding=UTF8'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            subprocess.run([str(pg_ctl), '-D', str(data), '-l', str(log), '-w', '-t', '30',
                            '-o', f"-k {sock} -c listen_addresses='' -p 56432", 'start'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
        except (OSError, subprocess.SubprocessError):
            print('BLOCKED: disposable database did not start; no workflow was run')
            return 2
        env = os.environ.copy()
        env['JARVIS_SANDBOX_PG_TEST'] = '1'
        env['JARVIS_SANDBOX_PG_SOCKET'] = str(sock)
        try:
            result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                                    cwd=ROOT, env=env, timeout=180)
            return result.returncode
        finally:
            subprocess.run([str(pg_ctl), '-D', str(data), '-m', 'fast', '-w', '-t', '30', 'stop'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)

if __name__ == '__main__':
    raise SystemExit(main())
