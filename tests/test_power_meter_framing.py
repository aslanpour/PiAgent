from collections import deque
from contextlib import redirect_stdout
import io
from pathlib import Path
import runpy
import struct
import sys
import time
import types
import unittest
from unittest.mock import patch

from piagent_test_support import load_agent


def packet():
    data = bytearray(130)
    struct.pack_into(">hhIh", data, 2, 12345, 25000, 50123, -4)
    struct.pack_into(">II", data, 16, 1234, 98765)
    return bytes(data)


class MeterSocket:
    def __init__(self, chunks):
        self.chunks = deque(chunks)
        self.commands = []
        self.empty_reads = 0

    def connect(self, address):
        pass

    def send(self, data):
        self.commands.append(data)
        return len(data)

    def sendall(self, data):
        self.send(data)

    def recv(self, size):
        if not self.chunks:
            self.empty_reads += 1
            if self.empty_reads > 20:
                raise RuntimeError("reader did not stop after EOF")
            return b""
        data = self.chunks.popleft()
        if len(data) > size:
            self.chunks.appendleft(data[size:])
        return data[:size]


class PowerMeterFramingTests(unittest.TestCase):
    def setUp(self):
        self.agent = load_agent()
        self.expected = [98765, 1234, 50.123, 2.5, 12.345, -4]

    def test_complete_packet_keeps_decoded_values(self):
        sock = self.agent.sock = MeterSocket([packet()])
        self.assertEqual(self.agent.read_power_meter(), self.expected)
        self.assertEqual(sock.commands, [b"\xf0"])

    def test_fragments_do_not_trigger_additional_meter_requests(self):
        data = packet()
        sock = self.agent.sock = MeterSocket([data[:10], data[10:50], data[50:]])
        self.assertEqual(self.agent.read_power_meter(), self.expected)
        self.assertEqual(sock.commands, [b"\xf0"])

    def test_read_does_not_consume_bytes_from_the_next_packet(self):
        data = packet()
        sock = self.agent.sock = MeterSocket([data[:10], data[10:] + data])
        self.assertEqual(self.agent.read_power_meter(), self.expected)
        self.assertEqual(self.agent.read_power_meter(), self.expected)
        self.assertEqual(sock.commands, [b"\xf0", b"\xf0"])

    def test_eof_is_reported_without_spinning_or_sending_more_requests(self):
        for prefix in [b"", packet()[:10]]:
            with self.subTest(prefix_length=len(prefix)):
                sock = self.agent.sock = MeterSocket([prefix] if prefix else [])
                with self.assertRaises(ConnectionError):
                    self.agent.read_power_meter()
                self.assertEqual(sock.commands, [b"\xf0"])
                self.assertEqual(sock.empty_reads, 1)

    def test_existing_socket_timeout_is_preserved(self):
        self.agent.sock = MeterSocket([])
        with patch.object(
            self.agent.sock, "recv", side_effect=TimeoutError("meter timed out")
        ):
            with self.assertRaisesRegex(TimeoutError, "meter timed out"):
                self.agent.read_power_meter()

    def test_standalone_reader_uses_one_request_for_fragmented_data(self):
        data = packet()
        sock = MeterSocket([data[:10], data[10:]])
        bluetooth = types.ModuleType("bluetooth")
        bluetooth.BluetoothSocket = lambda protocol: sock
        bluetooth.RFCOMM = 1
        bluetooth.btcommon = types.SimpleNamespace(BluetoothError=OSError)
        bluetooth.struct = struct
        path = Path(__file__).resolve().parents[1] / "usb_meter_connection.py"
        output = io.StringIO()
        with (
            patch.dict(sys.modules, {"bluetooth": bluetooth}),
            patch.object(time, "sleep", side_effect=RuntimeError("end test iteration")),
            redirect_stdout(output),
        ):
            with self.assertRaisesRegex(RuntimeError, "end test iteration"):
                runpy.run_path(str(path), run_name="__main__")
        self.assertIn("output= " + str(self.expected), output.getvalue())
        self.assertEqual(sock.commands, [b"\xf0"])


if __name__ == "__main__":
    unittest.main()
