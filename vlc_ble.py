
#!/usr/bin/env python3
"""
BLE-controlled VLC player for Raspberry Pi OS Lite.

BLE commands:
    play <filename>
    pause
    resume
    stop
    next
    previous
    volume <0-100>
    mute
    status

Videos are restricted to VIDEO_DIR.
Playback repeats the current video.
"""

import os
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from bluezero import adapter, peripheral


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

SERVICE_UUID = "4b5f0001-6d6f-4f6c-9d7a-52504934564c"
COMMAND_UUID = "4b5f0002-6d6f-4f6c-9d7a-52504934564c"

DEVICE_NAME = "Pi-VLC-Player"

VIDEO_DIR = Path(
    os.environ.get(
        "VIDEO_DIR",
        "/home/vu/vlc_ble/Videos"
    )
).expanduser().resolve()

STARTUP_VIDEO = os.environ.get(
    "STARTUP_VIDEO",
    "Pool_Kids.mp4"
).strip()

VLC_SOCKET = "/tmp/vlc_ble_rc.sock"

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".m4v", ".ts", ".avi"
}


# --------------------------------------------------
# VIDEO VALIDATION
# --------------------------------------------------

def video_path(name):

    name = name.strip()

    if not name:
        raise ValueError("Missing video filename")

    video = (VIDEO_DIR / name).resolve()

    try:
        video.relative_to(VIDEO_DIR)
    except ValueError:
        raise ValueError("Video must be inside VIDEO_DIR")

    if not video.is_file():
        raise ValueError("Video file not found")

    if video.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video format")

    return video


# --------------------------------------------------
# VLC PLAYER
# --------------------------------------------------

class VLCPlayer:

    def __init__(self):

        self.lock = threading.RLock()
        self.process = None
        self.socket = None
        self.closed = False

        self.start_vlc()

    def start_vlc(self):

        with self.lock:

            if self.process and self.process.poll() is None:
                return

            try:
                os.unlink(VLC_SOCKET)
            except FileNotFoundError:
                pass

            self.socket = None

            self.process = subprocess.Popen(
                [
                    "cvlc",
                    "--fullscreen",
                    "--no-video-title-show",
                    "--no-osd",
                    "--extraintf=oldrc",
                    "--rc-fake-tty",
                    f"--rc-unix={VLC_SOCKET}",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            sock = socket.socket(
                socket.AF_UNIX,
                socket.SOCK_STREAM
            )

            for _ in range(100):

                if self.process.poll() is not None:
                    sock.close()
                    raise RuntimeError("VLC exited during startup")

                try:
                    sock.connect(VLC_SOCKET)
                    self.socket = sock
                    return

                except (FileNotFoundError, ConnectionRefusedError):
                    time.sleep(0.1)

            sock.close()

            self.process.terminate()

            raise RuntimeError("VLC socket connection timeout")

    def send(self, command):

        with self.lock:

            if self.closed:
                raise RuntimeError("VLC player is closed")

            if not self.process or self.process.poll() is not None:
                raise RuntimeError("VLC is not running")

            if not self.socket:
                raise RuntimeError("VLC socket unavailable")

            try:
                self.socket.sendall(
                    (command + "\n").encode("utf-8")
                )

            except OSError:

                try:
                    self.socket.close()
                except OSError:
                    pass

                self.socket = None

                raise RuntimeError("VLC socket communication failed")

    def play_file(self, name):

        video = video_path(name)

        with self.lock:

            self.send("clear")
            self.send(f"add {video.as_uri()}")

            # Repeat the current playlist item.
            self.send("repeat on")

    def pause(self):
        self.send("pause")

    def resume(self):
        self.send("play")

    def stop(self):
        self.send("stop")

    def next(self):
        self.send("next")

    def previous(self):
        self.send("prev")

    def volume(self, value):

        value = int(value)

        if not 0 <= value <= 100:
            raise ValueError("Volume must be 0-100")

        self.send(f"volume {value}")

    def mute(self):
        self.send("volume 0")

    def status(self):
        self.send("status")

    def close(self):

        with self.lock:

            if self.closed:
                return

            self.closed = True

            if self.socket:

                try:
                    self.socket.sendall(b"quit\n")
                except OSError:
                    pass

                try:
                    self.socket.close()
                except OSError:
                    pass

                self.socket = None

            if self.process:

                try:
                    self.process.wait(timeout=5)

                except subprocess.TimeoutExpired:

                    self.process.terminate()

                    try:
                        self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait()

                self.process = None

            try:
                os.unlink(VLC_SOCKET)
            except FileNotFoundError:
                pass


# --------------------------------------------------
# MAIN APPLICATION
# --------------------------------------------------

def main():

    if not VIDEO_DIR.is_dir():
        raise RuntimeError(
            f"Video directory does not exist: {VIDEO_DIR}"
        )

    if STARTUP_VIDEO:
        video_path(STARTUP_VIDEO)

    adapters = list(adapter.Adapter.available())

    if not adapters:
        raise RuntimeError("No Bluetooth adapter found")

    bluetooth_adapter = adapters[0]

    if not bluetooth_adapter.powered:

        print("Powering Bluetooth adapter ON", flush=True)

        bluetooth_adapter.powered = True

    player = VLCPlayer()

    if STARTUP_VIDEO:
        player.play_file(STARTUP_VIDEO)

    # Serialise incoming BLE commands.
    command_lock = threading.Lock()

    def on_write(value, _options):

        with command_lock:

            try:

                command = bytes(value).decode(
                    "utf-8"
                ).strip()

                if not command:
                    raise ValueError("Empty command")

                parts = command.split(maxsplit=1)

                action = parts[0].lower()
                argument = parts[1].strip() if len(parts) > 1 else ""

                if action == "play":

                    if not argument:
                        raise ValueError("Filename missing")

                    player.play_file(argument)

                elif action == "pause":
                    player.pause()

                elif action == "resume":
                    player.resume()

                elif action == "stop":
                    player.stop()

                elif action == "next":
                    player.next()

                elif action == "previous":
                    player.previous()

                elif action == "volume":

                    if not argument:
                        raise ValueError("Volume missing")

                    player.volume(argument)

                elif action == "mute":
                    player.mute()

                elif action == "status":
                    player.status()

                else:

                    raise ValueError(
                        "Unknown command"
                    )

                print(
                    f"BLE command handled: {command}",
                    flush=True
                )

            except (
                UnicodeDecodeError,
                ValueError,
                OSError,
                RuntimeError
            ) as error:

                print(
                    f"BLE command rejected: {error}",
                    flush=True
                )

    # --------------------------------------------------
    # BLE PERIPHERAL
    # --------------------------------------------------

    ble = peripheral.Peripheral(
        adapter_address=bluetooth_adapter.address,
        local_name=DEVICE_NAME,
        appearance=0,
    )

    ble.add_service(
        srv_id=1,
        uuid=SERVICE_UUID,
        primary=True,
    )

    ble.add_characteristic(
        srv_id=1,
        chr_id=1,
        uuid=COMMAND_UUID,
        value=[],
        notifying=False,
        flags=[
            "write",
            "write-without-response"
        ],
        write_callback=on_write,
    )

    # --------------------------------------------------
    # SHUTDOWN
    # --------------------------------------------------

    shutdown_event = threading.Event()

    def shutdown(_signum, _frame):

        if shutdown_event.is_set():
            return

        shutdown_event.set()

        print("Shutting down VLC BLE player", flush=True)

        player.close()

        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print("----------------------------------", flush=True)
    print("Raspberry Pi BLE VLC Player", flush=True)
    print(f"BLE Name: {DEVICE_NAME}", flush=True)
    print(f"Video Directory: {VIDEO_DIR}", flush=True)
    print(f"Startup Video: {STARTUP_VIDEO}", flush=True)
    print("----------------------------------", flush=True)

    try:
        ble.publish()

    finally:
        player.close()


if __name__ == "__main__":
    main()
