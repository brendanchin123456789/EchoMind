"""On-demand Windows launcher, independent of the terminal that starts it."""
from __future__ import annotations

import argparse
import csv
import importlib.util
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASK = 'EchoMind-fyp'
URL = 'http://localhost:5173'
NS = 'http://schemas.microsoft.com/windows/2004/02/mit/task'


def command(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, errors='replace', check=False)


def task_command(*args: str) -> str:
    result = command('schtasks.exe', *args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout


def ready() -> bool:
    # Local health checks must not go through a machine's HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f'{URL}/api/health', timeout=2) as response:
            return response.status == 200 and __import__('json').loads(response.read()).get('status') == 'ok'
    except (OSError, urllib.error.URLError):
        return False


def existing_task() -> bool:
    result = command('schtasks.exe', '/Query', '/TN', TASK, '/XML')
    if result.returncode:
        return False
    tree = ET.fromstring(result.stdout.strip().lstrip('\ufeff'))
    args = tree.findtext(f'.//{{{NS}}}Arguments')
    if args != f'"{ROOT / "run_server.py"}"':
        raise RuntimeError(f'{TASK} belongs to a different installation; it was left unchanged.')
    return True


def register_task() -> None:
    pythonw = Path(sys.executable).with_name('pythonw.exe')
    if not pythonw.is_file():
        raise RuntimeError(f'Python windowless launcher not found: {pythonw}')
    identity = command('whoami.exe', '/user', '/fo', 'csv', '/nh')
    if identity.returncode:
        raise RuntimeError('Could not identify the current Windows account.')
    sid = next(csv.reader(identity.stdout.strip().splitlines()))[1]
    # No time/logon trigger, administrator rights, or stored credentials.
    task = ET.Element('Task', version='1.2', xmlns=NS)
    info = ET.SubElement(task, 'RegistrationInfo')
    ET.SubElement(info, 'Description').text = 'EchoMind local server. Started manually with Start EchoMind.cmd.'
    principals = ET.SubElement(task, 'Principals')
    principal = ET.SubElement(principals, 'Principal', id='User')
    for name, value in [('UserId', sid), ('LogonType', 'InteractiveToken'), ('RunLevel', 'LeastPrivilege')]:
        ET.SubElement(principal, name).text = value
    settings = ET.SubElement(task, 'Settings')
    for name, value in [
        ('MultipleInstancesPolicy', 'IgnoreNew'), ('DisallowStartIfOnBatteries', 'false'),
        ('StopIfGoingOnBatteries', 'false'), ('AllowStartOnDemand', 'true'),
        ('Enabled', 'true'), ('ExecutionTimeLimit', 'PT0S'),
    ]:
        ET.SubElement(settings, name).text = value
    action = ET.SubElement(ET.SubElement(task, 'Actions', Context='User'), 'Exec')
    ET.SubElement(action, 'Command').text = str(pythonw)
    ET.SubElement(action, 'Arguments').text = f'"{ROOT / "run_server.py"}"'
    ET.SubElement(action, 'WorkingDirectory').text = str(ROOT)
    config = ROOT / 'data' / 'tmp' / 'server-task.xml'
    config.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(task).write(config, encoding='utf-16', xml_declaration=True)
    try:
        task_command('/Create', '/TN', TASK, '/XML', str(config), '/F')
    finally:
        config.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--no-browser', action='store_true')
    options = parser.parse_args()
    try:
        if os.name != 'nt':
            raise RuntimeError('On macOS/Linux, run: python api.py')
        installed = existing_task()
        if options.stop:
            if installed:
                task_command('/End', '/TN', TASK)
                # /End acknowledges the request before the process has exited.
                for _ in range(30):
                    if not ready():
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError('The server has not stopped yet. Check the EchoMind-fyp task in Task Scheduler.')
            print('EchoMind stopped. Start EchoMind.cmd opens it again.')
            return 0
        if ready():
            if not installed:
                raise RuntimeError('Port 5173 is in use outside this launcher. Stop that server first.')
        else:
            if importlib.util.find_spec('fastapi') is None:
                raise RuntimeError('Install dependencies first: python -m pip install -r requirements.txt')
            register_task()
            task_command('/Run', '/TN', TASK)
            for _ in range(30):
                if ready():
                    break
                time.sleep(1)
            else:
                raise RuntimeError('Server did not start. Check data/logs/server.log for details.')
        print(f'EchoMind is running at {URL}')
        print('You can close this window. Use Stop EchoMind.cmd to stop the server.')
        if not options.no_browser:
            webbrowser.open(URL)
        return 0
    except (OSError, RuntimeError, ET.ParseError) as error:
        print(f'Could not {"stop" if options.stop else "start"} EchoMind: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
