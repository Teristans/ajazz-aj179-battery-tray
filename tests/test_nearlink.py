"""星闪（NearLink）协议解析的离线测试，不需要硬件。"""

from __future__ import annotations

import unittest

import aj179_battery as core


class NearLinkFrameTest(unittest.TestCase):
    def test_query_frame_layout(self):
        frame = core._nl_build(core.NL_INFO_CLASS)
        self.assertEqual(len(frame), 64)
        self.assertEqual(frame[:7], bytes([0x06, 0x05, 0x01, 0x00, 0x00, 0x00, 0x00]))
        self.assertEqual(frame[7:], bytes(57))

    def test_info_reply_percent(self):
        # 06 05 24 00 00 01 | 载荷 35 字节
        value = bytearray(35)
        value[1:3] = b"\x25\x6d"  # 产品 PID，非零 = 鼠标在线
        value[7] = 0x5A  # 90%
        frame = bytes([0x06, 0x05, 0x24, 0x00, 0x00, 0x01]) + bytes(value)
        payload = core._nl_frame_value(frame)
        self.assertEqual(len(payload), 35)
        self.assertEqual(core._nl_parse_percent(payload), 90)

    def test_empty_block_means_sleeping(self):
        value = bytearray(35)  # PID 两字节为 0
        value[7] = 0x3C
        self.assertIsNone(core._nl_parse_percent(bytes(value)))

    def test_out_of_range_percent(self):
        value = bytearray(35)
        value[1:3] = b"\x25\x6d"
        value[7] = 101
        self.assertIsNone(core._nl_parse_percent(bytes(value)))

    def test_short_payload(self):
        self.assertIsNone(core._nl_parse_percent(b"\x00\x01\x02"))
        self.assertIsNone(core._nl_parse_percent(None))

    def test_link_notify_frame(self):
        frame = bytes([0x06, 0xFA, 0x02, 0x00, 0x00, 0x01, 0x00])
        self.assertEqual(frame[5], core.NL_TAG_LINK)
        self.assertEqual(core._nl_frame_value(frame), b"\x00")

    def test_battery_push_frame(self):
        frame = bytes([0x06, 0xFA, 0x03, 0x00, 0x00, 0x03, 0x64, 0x01])
        self.assertEqual(frame[5], core.NL_TAG_BATTERY)
        self.assertEqual(core._nl_frame_value(frame), b"\x64\x01")


class NearLinkNodeTest(unittest.TestCase):
    def test_receiver_is_not_body(self):
        self.assertFalse(core._nl_is_body({"product_id": core.NL_RECEIVER_PID, "product_string": "AJAZZ NearLink"}))

    def test_known_body_pid(self):
        self.assertTrue(core._nl_is_body({"product_id": 0x6D25, "product_string": "AJ159 NL P"}))

    def test_body_by_product_name(self):
        self.assertTrue(core._nl_is_body({"product_id": 0x9999, "product_string": "AJ159 NL P"}))

    def test_generic_nearlink_is_receiver(self):
        self.assertFalse(core._nl_is_body({"product_id": 0x9999, "product_string": "AJAZZ NearLink"}))


if __name__ == "__main__":
    unittest.main()
