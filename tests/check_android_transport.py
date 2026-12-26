"""Manual opt-in USB check of a freshly launched Android transport client, no player login."""
import argparse
from pathlib import Path
import re
import subprocess
from time import sleep
from xml.etree import ElementTree

_PACKAGE = 'org.rover.tianmen.delivery'


def check(adb: str, evidence: Path, serial: str | None = None) -> None:
    evidence.mkdir(parents=True, exist_ok=True)
    device = ['-s', serial] if serial else ['-d']

    def run(*args):
        return subprocess.check_output([adb, *device, *args], timeout=25)

    def screen():
        sleep(.5)
        for _ in range(3):
            xml = run('exec-out', 'uiautomator', 'dump', '/dev/tty')
            if b'</hierarchy>' in xml:
                page = ElementTree.fromstring(xml[xml.index(b'<hierarchy'):xml.index(b'</hierarchy>')+12])
                if any(n.get('package') == _PACKAGE for n in page.iter('node')):
                    return [n for n in page.iter('node') if n.get('package') == _PACKAGE]
            sleep(1)
        raise RuntimeError("Open the Android transport main menu and keep the tablet unlocked.")

    def capture(name):
        data = run('exec-out', 'screencap', '-p')
        if not data.startswith(b'\x89PNG'):
            raise RuntimeError("No PNG captured")
        (evidence / (name + '.png')).write_bytes(data)

    def find(nodes, text, count=1):
        matches = [n for n in nodes if text.casefold() in (
            n.get('text', '').strip().casefold(), n.get('content-desc', '').strip().casefold())]
        if len(matches) != count:
            raise AssertionError(f'{text} expected {count}, saw {len(matches)} in {len(nodes)} game nodes')
        return matches[0]

    def tap(nodes, text, count=1):
        x, y, xx, yy = map(int, re.findall(r'\d+', find(nodes, text, count).get('bounds')))
        run('shell', 'input', 'tap', str((x+xx)//2), str((y+yy)//2))

    def layout(nodes, count):
        def bounds(label):
            keys = [n for n in nodes if n.get('content-desc') == label]
            if len(keys) != count:
                raise AssertionError(f'{label} expected {count}, saw {len(keys)}')
            return [tuple(map(int, re.findall(r'\d+', n.get('bounds')))) for n in keys]

        assert not any(n.get('content-desc') in ('左转', '右转', '保舵', 'D 挡') for n in nodes)
        for wheel, reverse, brake, gas in zip(*map(bounds, ('方向盘', '倒车', '制动', '油门'))):
            assert wheel[2] <= gas[0] and reverse[0] == brake[0] == gas[0]
            assert reverse[3] <= brake[1] and brake[3] <= gas[1]
        for column in zip(*map(bounds, ('菜单', '视角', '全图', '镜正', '换车'))):
            assert all(previous[0] == following[0] and previous[3] <= following[1]
                       for previous, following in zip(column, column[1:]))

    for mode, seats in (('单人运输', 1), ('同机双人', 2)):
        home = screen()
        for label in ('单人运输','同机双人','局域网联机','运输记录','游戏设置'):
            find(home, label)
        capture('home')
        tap(home, mode)
        setup = screen()
        find(setup, '短途')
        find(setup, '普通')
        capture(f'setup-{seats}')
        tap(setup, '出发' if seats == 1 else '开启双窗')
        sleep(3)
        driving = screen()
        find(driving, '菜单', seats)
        find(driving, '解除驻车', seats)
        layout(driving, seats)
        find(driving, 'P 挡 · 限速 0 km/h', seats)
        capture(f'driving-{seats}')
        tap(driving, 'P 挡 · 限速 0 km/h', seats)
        after = screen()
        find(after, 'P 挡 · 限速 6 km/h')
        if seats == 2:
            find(after, 'P 挡 · 限速 0 km/h')
        tap(after, '解除驻车', seats)
        sleep(.5)
        after = screen()
        find(after, 'D 挡 · 限速 6 km/h')
        tap(after, '视角', seats)
        sleep(1)
        cab = screen()
        layout(cab, seats)
        capture(f'cab-{seats}')
        tap(cab, '全图', seats)
        sleep(1)
        layout(screen(), seats)
        capture(f'map-{seats}')
        tap(screen(), '菜单', seats)
        pause = screen()
        find(pause, '继续驾驶')
        capture(f'pause-{seats}')
        tap(pause, '重新开始')
        tap(screen(), '确认重开')
        sleep(1)
        restarted = screen()
        find(restarted, 'P 挡 · 限速 0 km/h', seats)
        find(restarted, '解除驻车', seats)
        tap(restarted, '菜单', seats)
        tap(screen(), '结束本局')
        tap(screen(), '确认结束')
        find(screen(), '单人运输')
        print(f'{mode} PASS', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial', help='explicit adb serial for a dedicated test device or emulator')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    check(args.adb, args.output, args.serial)
