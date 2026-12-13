"""
protocol.py - Wire format shared by the game server and clients.

Two kinds of messages:

1. STATE packets (player position updates), fixed 22-byte binary layout:
       type (B) | player_id (B) | seq (I) | send_time (d) | x (f) | y (f)
   - seq       : per-player sequence number, used to detect loss and reordering
   - send_time : sender's wall clock (time.time()); all Mininet hosts share one
                 kernel clock, so receiver_time - send_time = one-way latency

2. CONTROL messages (JOIN / WELCOME / LEAVE) carried as JSON.

Over UDP a STATE packet is sent as one datagram (UDP keeps message boundaries).
Over TCP every message is framed as:  length (H, 2 bytes) | payload
because TCP is a byte stream with no message boundaries.
"""

import json
import struct

# Message types (first byte of every payload)
MSG_STATE = 1
MSG_JOIN = 10
MSG_WELCOME = 11
MSG_LEAVE = 12

STATE_FMT = "!BBIdff"                 # network byte order
STATE_SIZE = struct.calcsize(STATE_FMT)  # 22 bytes
LEN_FMT = "!H"
LEN_SIZE = struct.calcsize(LEN_FMT)

TCP_PORT = 7000   # control channel (and state channel in TCP mode)
UDP_PORT = 7001   # state channel in UDP (hybrid) mode


# ---------- STATE packets ----------

def pack_state(player_id, seq, send_time, x, y):
    return struct.pack(STATE_FMT, MSG_STATE, player_id, seq, send_time, x, y)


def unpack_state(data):
    """Return (player_id, seq, send_time, x, y) or None if the packet is malformed."""
    if len(data) != STATE_SIZE or data[0] != MSG_STATE:
        return None
    _, pid, seq, t, x, y = struct.unpack(STATE_FMT, data)
    return pid, seq, t, x, y


# ---------- CONTROL messages ----------

def pack_control(msg_type, obj):
    return bytes([msg_type]) + json.dumps(obj).encode("utf-8")


def unpack_control(payload):
    return payload[0], json.loads(payload[1:].decode("utf-8"))


# ---------- TCP framing ----------

def send_frame(sock, payload):
    """Send one length-prefixed frame. sendall() guarantees the whole frame is written."""
    sock.sendall(struct.pack(LEN_FMT, len(payload)) + payload)


def recv_exact(sock, n):
    """recv() may return fewer bytes than asked, so loop until exactly n bytes arrive."""
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("peer closed the connection")
        buf += chunk
    return buf


def recv_frame(sock):
    (length,) = struct.unpack(LEN_FMT, recv_exact(sock, LEN_SIZE))
    return recv_exact(sock, length)
