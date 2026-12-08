import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

d = sys.argv[1]
out, codef = os.path.join(d, "login.out"), os.path.join(d, "code.txt")
if os.path.exists(codef):
    os.remove(codef)
pid, fd = pty.fork()
if pid == 0:
    os.environ["TERM"] = "xterm-256color"
    os.execvp("cswap", ["cswap", "login"])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
log = open(out, "wb", buffering=0)
sent = False
deadline = time.time() + 3300
while time.time() < deadline:
    r, _, _ = select.select([fd], [], [], 1)
    if r:
        try:
            data = os.read(fd, 4096)
        except OSError as e:
            log.write(f"\n[read error {e}]\n".encode())
            break
        if not data:
            log.write(b"\n[eof]\n")
            break
        log.write(data)
        # answer terminal queries so the TUI does not stall or bail
        if b"\x1b[c" in data:
            os.write(fd, b"\x1b[?62c")
        if b"\x1b]11;?" in data:
            os.write(fd, b"\x1b]11;rgb:0000/0000/0000\x1b\\")
    if not sent and os.path.exists(codef):
        code = open(codef).read().strip()
        if code:
            os.write(fd, (code + "\r").encode())
            sent = True
            log.write(b"\n[code sent]\n")
    p, st = os.waitpid(pid, os.WNOHANG)
    if p:
        log.write(f"\n[exit status {st}]\n".encode())
        break
time.sleep(1)
try:
    p, st = os.waitpid(pid, os.WNOHANG)
    log.write(f"\n[final wait {p} {st}]\n".encode())
except Exception as e:
    log.write(f"\n[{e}]\n".encode())
