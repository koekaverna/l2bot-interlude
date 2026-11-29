"""XOR encryption of the game server: the client against a mirror of the Mobius Encryption.java."""

import os

from l2.protocol.crypto.game import GameCrypt, full_key


class ServerSide:
    """A port of Encryption.java: its own key copies for input and output."""

    def __init__(self, key):
        self.inp = bytearray(key)
        self.out = bytearray(key)

    @staticmethod
    def _adv(key, size):
        v = (int.from_bytes(key[8:12], "little") + size) & 0xFFFFFFFF
        key[8:12] = v.to_bytes(4, "little")

    def encrypt(self, data):
        prev, out = 0, bytearray()
        for i, b in enumerate(data):
            prev = b ^ self.out[i & 15] ^ prev
            out.append(prev)
        self._adv(self.out, len(data))
        return bytes(out)

    def decrypt(self, data):
        last, out = 0, bytearray()
        for i, b in enumerate(data):
            out.append(b ^ self.inp[i & 15] ^ last)
            last = b
        self._adv(self.inp, len(data))
        return bytes(out)


def test_both_directions_many_packets():
    key = full_key(os.urandom(8))
    client, server = GameCrypt(), ServerSide(key)
    client.set_key(key)
    for n in (1, 7, 16, 33, 300, 5):
        msg = os.urandom(n)
        assert server.decrypt(client.encrypt(msg)) == msg
        assert client.decrypt(server.encrypt(msg)) == msg


def test_disabled_is_passthrough():
    c = GameCrypt()
    assert c.encrypt(b"abc") == b"abc" and c.decrypt(b"abc") == b"abc"
