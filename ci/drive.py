#!/usr/bin/env python3
"""Install the release APK on the emulator and drive one real resolve + download.

Flow, matching how the app is actually used: share the link into the app,
relaunch so the home screen picks the shared link up, tap "لصق التالي" (that is
what triggers the resolve and the quality card), then tap "تحميل الكل" and
watch the card for percent, bytes and the done line.

Exits 0 only when the quality card appeared and no class error was logged.
"""
import glob
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

URL = os.environ.get('SMOKE_URL') or 'https://vt.tiktok.com/ZSsWGUWrY/'
SHOTS = '/tmp/shots'
LOG = '/tmp/smoke-log.txt'
PKG = 'app.hafzati.download'
os.makedirs(SHOTS, exist_ok=True)


def run(cmd, timeout=180):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return p.stdout + p.stderr


def shot(name):
    path = os.path.join(SHOTS, name + '.png')
    with open(path, 'wb') as f:
        subprocess.run('adb exec-out screencap -p', shell=True, stdout=f, timeout=90)
    print('shot', path, flush=True)


def nodes():
    run('adb shell uiautomator dump /sdcard/ui.xml')
    run('adb pull /sdcard/ui.xml /tmp/ui.xml')
    if not os.path.exists('/tmp/ui.xml'):
        return []
    try:
        root = ET.parse('/tmp/ui.xml').getroot()
    except Exception as e:
        print('parse failed', e, flush=True)
        return []
    out = []
    for n in root.iter('node'):
        b = n.get('bounds') or ''
        m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', b)
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        out.append({
            'text': (n.get('text') or '').strip(),
            'cls': n.get('class') or '',
            'cx': (x1 + x2) // 2,
            'cy': (y1 + y2) // 2,
            'w': x2 - x1,
            'h': y2 - y1,
        })
    return out


def texts(ns):
    return [n['text'] for n in ns if n['text']]


def find(ns, pred):
    for n in ns:
        if pred(n):
            return n
    return None


def tap(n, label=''):
    run(f'adb shell input tap {n["cx"]} {n["cy"]}')
    print('tapped', label or n['text'] or n['cls'], n['cx'], n['cy'], flush=True)
    time.sleep(1)


def state(ns):
    t = texts(ns)
    joined = ' '.join(t)
    tiles = any(k in joined for k in ('فيديو', 'صوت', '1080', '720', '480'))
    return {
        'tiles': tiles,
        'error': 'الخطأ اللي حصل' in joined,
        'crash': 'التطبيق وقع' in joined,
        'done': 'خلص' in joined,
        'checking': 'بيقرا' in joined,
        'pct': re.findall(r'\d+%', joined),
        'texts': t,
    }


def wait_boot(timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        if '1' in run('adb shell getprop sys.boot_completed'):
            pkgs = run('adb shell pm list packages 2>/dev/null')
            if 'package:' in pkgs:
                time.sleep(8)
                print('system ready', flush=True)
                return True
        time.sleep(5)
    print('system never became ready', flush=True)
    return False


def install(apk):
    for attempt in range(4):
        out = run(f'adb install -r "{apk}"', timeout=300)
        print('install attempt', attempt, out.strip()[-160:], flush=True)
        if 'Success' in out:
            return True
        time.sleep(15)
    return False


def main():
    apk = (glob.glob('apk/*.apk') or glob.glob('android/app/build/outputs/apk/release/*.apk'))[0]
    print('apk', apk, flush=True)
    if not wait_boot():
        return 1
    if not install(apk):
        return 1

    # 1) share the link into the app
    share = (f'adb shell am start -a android.intent.action.SEND -t text/plain '
             f'--es android.intent.extra.TEXT "{URL}" -n {PKG}/.ShareActivity')
    print(run(share).strip()[-200:], flush=True)
    time.sleep(5)
    shot('01-share-confirm')

    # 2) relaunch so home reads the shared list
    run(f'adb shell am force-stop {PKG}')
    run('adb logcat -c')
    run(f'adb shell am start -W -n {PKG}/.MainActivity')
    time.sleep(10)
    shot('02-home')
    ns = nodes()
    print('home:', texts(ns)[:12], flush=True)

    chip = find(ns, lambda n: 'الروابط المشتركة' in n['text'])
    print('shared chip:', chip['text'] if chip else None, flush=True)

    # 3) لصق التالي pulls the shared link in and starts the resolve. The chip
    # shows up once home has read the clipboard, which lags a cold start, so
    # give it up to half a minute before calling it missing.
    pn = find(ns, lambda n: 'لصق التالي' in n['text'])
    waited = 0
    while not pn and waited < 30:
        time.sleep(3)
        waited += 3
        ns = nodes()
        pn = find(ns, lambda n: 'لصق التالي' in n['text'])
    if not pn:
        print('no لصق التالي chip after %ds' % waited, flush=True)
        shot('03-no-chip')
        return 1
    tap(pn, 'لصق التالي')

    # 4) wait for the quality card
    tiles = False
    t0 = time.time()
    deadline = time.time() + 120
    i = 4
    while time.time() < deadline:
        time.sleep(2)
        st = state(nodes())
        print('poll', i, 't+%.1fs' % (time.time() - t0), 'tiles', st['tiles'], 'err', st['error'], 'checking', st['checking'],
              st['texts'], flush=True)
        shot(f'{i:02d}-resolve')
        i += 1
        if st['tiles'] or st['error'] or st['crash']:
            tiles = st['tiles']
            print('RESOLVE_SECONDS %.1f' % (time.time() - t0), flush=True)
            break

    # A direct file link can resolve to a card without quality tiles (the engine
    # may refuse it while the plain-HTTP path still works), so the download is
    # attempted whenever a card is on screen, not only when tiles are.
    card_seen = any('.' in t and len(t) < 80 for t in texts(nodes())) and 'الخطأ اللي حصل' not in ' '.join(texts(nodes()))
    if tiles or card_seen:
        # 5) start the download and watch percent, bytes and the done line
        btn = find(nodes(), lambda n: 'تحميل الكل' in n['text'])
        if btn:
            tap(btn, 'تحميل الكل')
            shot('19-tap')
        d = time.time() + 210
        j = 20
        while time.time() < d:
            # Short polls so a ten second transfer still lands mid-flight shots
            # with the percent, the bytes and the live speed on the card.
            time.sleep(3)
            st = state(nodes())
            print('dl', j, 'pct', st['pct'], 'done', st['done'], st['texts'], flush=True)
            shot(f'{j:02d}-download')
            j += 1
            joined = ' '.join(st['texts'])
            # A failure that is not a generic error still ends the wait, so the
            # card that carries the sentence is on screen when the shot is taken.
            if st['done'] or st['error'] or st['crash'] or any(
                k in joined for k in ('رفض', 'فشل', 'مش مسلّم', 'مش متاح', 'مش عارف', 'مش موجود', 'خلص')
            ):
                break
        shot('21-card-final')
        print('final card:', texts(nodes())[:24], flush=True)
        print('files in app dir:', run(f'adb shell ls -l /sdcard/Download | tail -5').strip(), flush=True)
        print('mp4 on device:', run("adb shell find /sdcard -name '*.mp4' -mmin -15 2>/dev/null | head -10").strip(), flush=True)
        # the downloads tab shows each job with its own state and message
        tab = find(nodes(), lambda n: 'التنزيلات' in n['text'])
        if tab:
            # the label sits under the icon; tap the icon inside the same button
            run(f'adb shell input tap {tab["cx"]} {tab["cy"] - 30}')
            print('tapped downloads tab', tab['cx'], tab['cy'] - 30, flush=True)
            time.sleep(3)
        if 'التنزيلات' not in ' '.join(texts(nodes())[:1]):
            # the label tap sometimes lands on the icon; use the tab's own slot
            size = run('adb shell wm size').strip()
            m = re.search(r'(\d+)x(\d+)', size)
            if m:
                w, h = int(m.group(1)), int(m.group(2))
                # التنزيلات is the second of the four tabs, not the middle of
                # the bar: 0.52 lands between tabs and opens ملفاتي instead.
                run(f'adb shell input tap {int(w * 0.38)} {int(h * 0.895)}')
                print('tapped tab slot', flush=True)
                time.sleep(3)
        shot('50-downloads-tab')
        print('downloads tab:', texts(nodes()), flush=True)
        print('media store:', run(f'adb shell content query --uri content://media/external/video/media --projection _display_name,_size | tail -5').strip(), flush=True)

    shot('99-final')
    log = run('adb logcat -d')
    with open(LOG, 'w') as f:
        f.write(log)
    fatal = 'NoClassDefFoundError' in log or 'ClassNotFoundException' in log
    print('RESULT tiles=%s class_error=%s' % (tiles, fatal), flush=True)
    print('final:', texts(nodes())[:24], flush=True)
    return 0 if (tiles and not fatal) else 1


if __name__ == '__main__':
    sys.exit(main())
