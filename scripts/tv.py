"""Connect, inspect, install or launch CleanFrame, or close/relaunch/uninstall another app.
These commands preserve Home/startup settings."""
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import subprocess
import time
import zipfile
from local_config import load_settings
from private_files import check_signed_widget

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('action', choices=['info', 'install', 'launch', 'close', 'relaunch', 'uninstall'])
parser.add_argument('--host')
parser.add_argument('--app', help='Target for close/relaunch/uninstall: a native app ID or a short name such as stremio.')
parser.add_argument('--yes', action='store_true', help='Confirm uninstall.')
args = parser.parse_args()
# Short names for the default Home apps; any other native app ID can be passed as is.
ALIASES = {
    'stremio': 'IkWsFHtOY9.Stremio', 'netflix': 'org.tizen.netflix-app', 'disneyplus': 'MCmYXNxgcu.DisneyPlus',
    'youtube': '9Ur5IzDKqV.TizenYouTube', 'appletv': 'com.samsung.tv.aria-video', 'primevideo': 'org.tizen.primevideo',
    'applemusic': 'org.tizen.apple.apple-music', 'spotify': 'rJeHak5zRg.Spotify',
}
target = None
if args.action in ('close', 'relaunch', 'uninstall'):
    if not args.app:
        raise SystemExit('Pass --app, for example --app stremio.')
    target = ALIASES.get(args.app.lower(), args.app)
    if not all(part and part.replace('-', '').replace('_', '').isalnum() for part in target.split('.')):
        raise SystemExit('Unexpected app ID: ' + target)
    if args.action == 'uninstall' and not args.yes:
        raise SystemExit('Uninstalling ' + target + ' removes it from the TV. Run again with --yes to confirm.')
config_file = ROOT / '.local/device.json'
config = json.loads(config_file.read_text()) if config_file.exists() else {}
host = args.host or config.get('host')
if not host:
    raise SystemExit('Add the TV address to .local/device.json or pass --host.')
ipaddress.ip_address(host)
try:
    settings = load_settings()
    sdb = settings['sdk_path'] / 'tools/sdb'
    if not sdb.is_file():
        raise ValueError('Local SDB tool missing. See docs/development.md.')
    app_id = settings['identity']['app_id']
    # Reject a mismatched or unsafe package before connecting to the device.
    widget = ROOT / 'dist/CleanFrame.wgt'
    if args.action == 'install':
        if not widget.exists():
            raise ValueError('Run npm run package first.')
        check_signed_widget(widget, settings['identity'])
except (ValueError, OSError, zipfile.BadZipFile) as error:
    message = str(error) if isinstance(error, ValueError) else 'Cannot read local SDK settings or signed widget.'
    raise SystemExit(message) from None


def run(*command, quiet=False):
    result = subprocess.run([str(sdb), *command], text=True, capture_output=True, timeout=45)
    output = result.stdout + result.stderr
    if not quiet:
        print(output, end='' if output.endswith('\n') else '\n', flush=True)
    if result.returncode:
        raise SystemExit('SDB command failed.')
    return output


serial = host + ':26101'
connected = run('connect', serial)
if 'connected to ' not in connected.lower() and 'already connected' not in connected.lower():
    raise SystemExit('TV connection was not confirmed.')
if args.action == 'info':
    run('-s', serial, 'capability')
elif args.action == 'launch':
    output = run('-s', serial, 'shell', '0', 'execute', app_id)
    if 'successfully launched' not in output:
        raise SystemExit('App launch was not confirmed. Check the TV.')
elif args.action in ('close', 'relaunch'):
    # The developer connection may end another app's process; the app keeps its data and sign-in.
    package_id = target.split('.')[0] if '.' in target and len(target.split('.')[0]) == 10 else target
    output = run('-s', serial, 'shell', '0', 'kill', package_id)
    if 'fail' in output.lower() or 'error' in output.lower():
        output = run('-s', serial, 'shell', '0', 'was_kill', target)
    print(target + ' close requested. Check the TV.')
    if args.action == 'relaunch':
        time.sleep(2)
        output = run('-s', serial, 'shell', '0', 'execute', target)
        if 'successfully launched' not in output:
            raise SystemExit('Relaunch was not confirmed. Check the TV.')
elif args.action == 'uninstall':
    output = run('-s', serial, 'shell', '0', 'vd_appuninstall', target)
    if 'uninstall completed' not in output.lower():
        raise SystemExit('Uninstall was not confirmed. Check the TV.')
    print(target + ' uninstalled.')
else:
    digest = hashlib.sha256(widget.read_bytes()).hexdigest()[:12]
    remote = '/home/owner/share/tmp/sdk_tools/CleanFrame-' + digest + '-' + str(time.time_ns()) + '.wgt'
    pushed = run('-s', serial, 'push', str(widget), remote)
    if '1 file(s) pushed' not in pushed or 'failed' in pushed.lower():
        raise SystemExit('Widget transfer was not confirmed.')
    output = run('-s', serial, 'shell', '0', 'vd_appinstall', app_id, remote)
    if 'install completed' not in output or 'install failed' in output:
        raise SystemExit('TV installation failed or was not confirmed.')
    installed = run('-s', serial, 'shell', '0', 'applist', quiet=True)
    if app_id not in installed:
        raise SystemExit('App was not found in the installed-app list.')
    print('CleanFrame installation confirmed. Startup defaults are unchanged.')
