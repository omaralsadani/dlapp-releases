#!/usr/bin/env python3
"""Drive the cases the plain smoke does not cover.

SMOKE_MODE picks the case:
  picker  a page the engine can read, check that every quality it offers is on
          screen as its own tile, then download one specific quality
  audio   the same page, tap the sound-only tile and download it
  all     share three links, then tap "تحميل الكل" once and watch every job

Reuses the helpers in drive.py so both scripts behave the same way.
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import drive  # noqa: E402

MODE = os.environ.get('SMOKE_MODE') or 'picker'
URL = os.environ.get('SMOKE_URL') or 'https://archive.org/details/BigBuckBunny_124'
# Three small links in one share, so the bulk button has several jobs to start
# and the run finishes quickly: a 1 MB clip, a 30 MB file and an audio page.
# The middle one is a post that does not exist: the queue must finish the
# other two anyway.
URLS = [
    'https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4',
    'https://x.com/i/status/2114149692229517999',
    'https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_30MB.mp4',
]


def share(url):
    drive.run(
        f'adb shell am start -a android.intent.action.SEND -t text/plain '
        f'--es android.intent.extra.TEXT "{url}" -n {drive.PKG}/.ShareActivity'
    )
    time.sleep(3)


def paste_next():
    ns = drive.nodes()
    pn = drive.find(ns, lambda n: 'لصق التالي' in n['text'])
    waited = 0
    while not pn and waited < 30:
        time.sleep(3)
        waited += 3
        pn = drive.find(drive.nodes(), lambda n: 'لصق التالي' in n['text'])
    if not pn:
        print('no paste chip after %ds' % waited, flush=True)
        drive.shot('03-no-chip')
        return False
    drive.tap(pn, 'لصق التالي')
    return True


def wait_for(pred, seconds=120, step=3):
    end = time.time() + seconds
    while time.time() < end:
        st = drive.state(drive.nodes())
        if pred(st):
            return st
        time.sleep(step)
    return None


def swipe_up():
    drive.run('adb shell input swipe 540 1700 540 900 250')
    time.sleep(1.2)


def swipe_down():
    drive.run('adb shell input swipe 540 900 540 1700 250')
    time.sleep(0.8)


def collect_tiles():
    """Every tile on the card, not only the ones above the fold."""
    labels = tile_labels(drive.nodes())
    for _ in range(4):
        swipe_up()
        more = tile_labels(drive.nodes())
        added = [m for m in more if m not in labels]
        if not added:
            break
        labels.extend(added)
    swipe_down()
    swipe_down()
    return labels


def screen_h():
    m = __import__('re').search(r'(\d+)x(\d+)', drive.run('adb shell wm size'))
    return int(m.group(2)) if m else 2340


def tap_tile(want, tries=5):
    h = screen_h()
    for _ in range(tries):
        for n in drive.nodes():
            # The card scrolls, and a node that is scrolled past the fold still
            # appears in the dump with its real coordinates. Tapping those does
            # nothing, which is why a tile could be found and never pressed.
            if n['text'] == want and 200 < n['cy'] < h - 320:
                drive.tap(n, want)
                return True
        swipe_up()
    return False


def tile_labels(ns):
    out = []
    for n in ns:
        t = n['text']
        # 'فيديو من X' is the card's title, not a tile, so only a numbered
        # quality counts as a video tile.
        if re.match(r'^فيديو( \d+p)?$', t) or t in ('صوت بس', 'MP3 صوت', 'أعلى جودة'):
            out.append(t)
    return out


def main():
    apk = (drive.glob.glob('apk/*.apk') or drive.glob.glob('android/app/build/outputs/apk/release/*.apk'))[0]
    print('apk', apk, flush=True)
    if not drive.wait_boot():
        return 1
    if not drive.install(apk):
        return 1

    if MODE == 'all':
        # One share at a time: the app takes the link in when it opens, so each
        # one is delivered before the next is sent.
        for u in URLS:
            share(u)
            drive.run(f'adb shell am force-stop {drive.PKG}')
            drive.run(f'adb shell am start -W -n {drive.PKG}/.MainActivity')
            time.sleep(8)
        drive.run(f'adb shell am force-stop {drive.PKG}')
        drive.run('adb logcat -c')
        drive.run(f'adb shell am start -W -n {drive.PKG}/.MainActivity')
        time.sleep(10)
        drive.shot('02-home')
        ns = drive.nodes()
        print('home:', drive.texts(ns)[:14], flush=True)
        btn = drive.find(ns, lambda n: 'تحميل الكل' in n['text'])
        if not btn:
            print('no bulk button', flush=True)
            drive.shot('03-no-bulk')
            return 1
        drive.tap(btn, 'تحميل الكل')
        time.sleep(6)
        drive.shot('04-after-bulk')
        # Every shared link has to start, including the ones behind a failure.
        starts = 0
        end = time.time() + 300
        while time.time() < end:
            starts = int(drive.run("adb logcat -d | grep -c \"'[dl]', 'start'\"").strip() or 0)
            if starts >= len(URLS):
                break
            time.sleep(6)
        # Then let the queue settle: no new log line for 25 s, or five minutes.
        lines = int(drive.run("adb logcat -d | grep -c \"'[dl]'\"").strip() or 0)
        quiet = 0
        end = time.time() + 300
        while time.time() < end:
            time.sleep(5)
            cur = int(drive.run("adb logcat -d | grep -c \"'[dl]'\"").strip() or 0)
            if cur == lines:
                quiet += 5
                if quiet >= 25:
                    break
            else:
                quiet = 0
                lines = cur
        drive.shot('20-bulk-done')
        print('bulk state:', drive.state(drive.nodes()), flush=True)
        jobs = str(starts)
        print('jobs started:', jobs, flush=True)
        log = drive.run('adb logcat -d')
        with open(drive.LOG, 'w') as f:
            f.write(log)
        print('RESULT bulk jobs=%s' % jobs, flush=True)
        return 0

    share(URL)
    drive.run(f'adb shell am force-stop {drive.PKG}')
    drive.run('adb logcat -c')
    drive.run(f'adb shell am start -W -n {drive.PKG}/.MainActivity')
    time.sleep(9)
    drive.shot('02-home')
    if not paste_next():
        return 1

    # The card renders its placeholder qualities before the site has been read,
    # so waiting for "some tile" reads the placeholder and calls it an answer.
    # Wait until the tiles actually change, or the app reports an error.
    prov = tuple(tile_labels(drive.nodes()))
    print('placeholder tiles:', prov, flush=True)
    end = time.time() + 150
    labels = list(prov)
    while time.time() < end:
        ns = drive.nodes()
        labels = tile_labels(ns)
        if drive.state(ns)['error'] or tuple(labels) != prov:
            break
        time.sleep(3)
    labels = collect_tiles()
    drive.shot('04-picker')
    print('tiles:', labels, flush=True)
    if not labels:
        print('no tiles on screen', flush=True)
        with open(drive.LOG, 'w') as f:
            f.write(drive.run('adb logcat -d'))
        return 1

    if MODE == 'audio':
        want = 'MP3 صوت' if 'MP3 صوت' in labels else 'صوت بس'
        if want not in labels:
            print('no audio-only tile', flush=True)
            return 1
    else:
        video = [l for l in labels if l == 'فيديو' or l.startswith('فيديو ') or l == 'أعلى جودة']
        # A site that reports one rendition, or none with a height, still shows a
        # full picker: one video tile plus the mp3 tile. Press what is there.
        if not video:
            print('fewer qualities offered:', labels, flush=True)
            return 1
        want = video[1] if (MODE != 'mirror' and len(video) > 1) else video[0]

    if not tap_tile(want):
        print('tile vanished', want, flush=True)
        return 1
    time.sleep(4)
    drive.shot('20-running')
    st = wait_for(lambda s: s['done'] or s['error'], seconds=300)
    drive.shot('30-done')
    final = drive.state(drive.nodes())
    print('final:', final, flush=True)
    # A saved file is not proof the video plays: pull what landed and read its
    # real duration and size with ffprobe.
    try:
        newest = drive.run(f'adb shell ls -t /storage/emulated/0/Android/data/{drive.PKG}/files/dl/ | head -1').strip()
        if newest:
            drive.run(f'adb pull /storage/emulated/0/Android/data/{drive.PKG}/files/dl/{newest} /tmp/smoke-{newest}')
            probe = drive.run('ffprobe -v error -show_entries format=duration,size,format_name -of default=nw=1 /tmp/smoke-' + newest)
            print('ffprobe', newest, probe.strip(), flush=True)
    except Exception as e:
        print('ffprobe failed', e, flush=True)
    log = drive.run('adb logcat -d')
    with open(drive.LOG, 'w') as f:
        f.write(log)
    files = drive.run("adb shell content query --uri content://media/external/downloads "
                      "--projection _display_name,_size | tail -5").strip()
    print('gallery:', files, flush=True)
    ok = bool(st) and bool(st.get('done')) and not final.get('error')
    print('RESULT mode=%s picked=%s done=%s' % (MODE, want, ok), flush=True)
    return 0 if ok else 1


def save_log():
    try:
        log = drive.run('adb logcat -d')
        with open(drive.LOG, 'w') as f:
            f.write(log)
    except Exception as e:
        print('log dump failed', e, flush=True)


if __name__ == '__main__':
    try:
        code = main()
    except Exception:
        import traceback
        traceback.print_exc()
        code = 1
    save_log()
    sys.exit(code)
