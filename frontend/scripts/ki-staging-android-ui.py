"""Smoke test the installed APK using Android accessibility and touch events."""
import os
import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = 'de.aplussolution.staging'
EMAIL = 'ki-assistant.qa@example.test'
PASSWORD = Path(os.environ['QA_PASSWORD_FILE']).read_text().strip()


def adb(*arguments, timeout=15):
    command = subprocess.run(['adb', *arguments], capture_output=True, timeout=timeout)
    if command.returncode:
        # Never include input text or credentials in failures.
        raise RuntimeError(f'ADB operation failed: {arguments[0]}')
    return command.stdout.decode(errors='replace')


def read_nodes():
    adb('shell', 'uiautomator dump /sdcard/ki-qa-window.xml')
    return list(ET.fromstring(adb('shell', 'cat /sdcard/ki-qa-window.xml')).iter('node'))


def wait_for_select(selector, label, seconds=42):
    expires = time.monotonic() + seconds
    while time.monotonic() < expires:
        try:
            nodes = read_nodes()
            matches = [node for node in nodes if selector(node)]
            if matches:
                return matches
        except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise RuntimeError(f'Android did not show {label}')


def label_is(node, value):
    return any(value.casefold() in node.get(key, '').casefold() for key in ('text', 'content-desc'))


def tap(node):
    left, top, right, bottom = map(int, re.findall(r'\d+', node.get('bounds', '')))
    adb('shell', f'input tap {(left + right) // 2} {(top + bottom) // 2}')


def input_text(value):
    adb('shell', 'input text ' + shlex.quote(value.replace(' ', '%s')))


adb('shell', f'am start -W -n {PACKAGE}/.MainActivity', timeout=30)
try:
    wait_for_select(lambda n: n.get('class') == 'android.widget.EditText' and n.get('password') == 'true', 'login password field')
    fields = read_nodes()
    tap(next(n for n in fields if n.get('class') == 'android.widget.EditText' and n.get('password') != 'true'))
    input_text(EMAIL)
    tap(next(n for n in read_nodes() if n.get('class') == 'android.widget.EditText' and n.get('password') == 'true'))
    input_text(PASSWORD)
    adb('shell', 'input keyevent 4')
    tap(wait_for_select(lambda n: label_is(n, 'Anmelden'), 'sign-in button')[0])
    tap(wait_for_select(lambda n: label_is(n, 'KI-Assistent'), 'authenticated assistant tab')[0])
    print('STAGING_ANDROID_LOGIN=PASS official APK installed and logged in', flush=True)
    fields = wait_for_select(lambda n: n.get('class') == 'android.widget.EditText', 'assistant question field')
    tap(fields[-1])
    input_text('Wie viele Schichten hatte Dana Fixture vom 01.01.2026 bis zum 30.06.2026?')
    adb('shell', 'input keyevent 4')
    tap(wait_for_select(lambda n: label_is(n, 'Frage senden'), 'assistant send button')[0])
    wait_for_select(lambda n: label_is(n, 'Geleistete Schichten'), 'live assistant report', seconds=55)
    print('STAGING_ANDROID_REPORT=PASS native app returned the live staging report', flush=True)
except RuntimeError:
    try:
        current = adb('shell', 'dumpsys activity activities')
        print('\n'.join(line for line in current.splitlines() if 'ResumedActivity' in line)[:500])
        print(adb('shell', 'dumpsys webviewupdate')[:600])
    except RuntimeError:
        print('Android emulator disconnected before activity diagnostics.')
    raise
