"""RAID service parser and safety-guard tests.

Run from backend/:  venv/bin/python -m unittest tests.test_raid_service
Pure parsing + validation only: no RAID command is ever executed.
"""
import json
import unittest
from unittest import mock

from app.services import raid_service
from app.services.raid_service import (
    RaidService,
    parse_arcconf_config,
    parse_mac_appleraid_list,
    parse_ssacli_config,
    parse_ssacli_status,
    parse_storcli_json,
)

STORCLI = json.dumps({
    "Controllers": [{
        "Command Status": {"Controller": 0, "Status": "Success"},
        "Response Data": {
            "Basics": {"Controller": 0, "Model": "PERC H730P Mini", "Serial Number": "ABC123"},
            "Version": {"Firmware Version": "4.300.00-8352"},
            "Status": {"Controller Status": "Optimal"},
            "VD LIST": [{"DG/VD": "0/0", "TYPE": "RAID1", "State": "Optl", "Access": "RW", "Cache": "RWBD", "Size": "930.390 GB", "Name": "os"}],
            "PD LIST": [
                {"EID:Slt": "32:0", "DID": 0, "State": "Onln", "DG": 0, "Size": "931.0 GB", "Intf": "SATA", "Med": "HDD", "Model": "ST1000NM"},
                {"EID:Slt": "32:1", "DID": 1, "State": "Onln", "DG": 0, "Size": "931.0 GB", "Intf": "SATA", "Med": "HDD", "Model": "ST1000NM"},
                {"EID:Slt": "32:2", "DID": 2, "State": "UGood", "DG": "-", "Size": "1.818 TB", "Intf": "SAS", "Med": "HDD", "Model": "MG04"},
                {"EID:Slt": "32:3", "DID": 3, "State": "GHS", "DG": "-", "Size": "1.818 TB", "Intf": "SAS", "Med": "HDD", "Model": "MG04"},
            ],
            "Cachevault_Info": [{"Model": "CVPM02", "State": "Optimal"}],
        },
    }]
})

SSACLI = """
Smart Array P440ar in Slot 0 (Embedded)   (sn: PDNLH0BRH8V2DV)

   Array A (SAS, Unused Space: 0  MB)

      logicaldrive 1 (558.88 GB, RAID 1, OK)

      physicaldrive 1I:1:1 (port 1I:box 1:bay 1, SAS HDD, 600 GB, OK)
      physicaldrive 1I:1:2 (port 1I:box 1:bay 2, SAS HDD, 600 GB, OK)
      physicaldrive 1I:1:4 (port 1I:box 1:bay 4, SAS HDD, 600 GB, OK, spare)

   Unassigned

      physicaldrive 1I:1:3 (port 1I:box 1:bay 3, SAS HDD, 600 GB, OK)
"""

SSACLI_STATUS = """
Smart Array P440ar in Slot 0 (Embedded)
   Controller Status: OK
   Cache Status: OK
   Battery/Capacitor Status: OK
"""

ARCCONF = """
Controllers found: 1
----------------------------------------------------------------------
Controller information
----------------------------------------------------------------------
   Controller Status                        : Optimal
   Controller Model                         : Adaptec ASR8805
   Controller Serial Number                 : 7A4512345
   Firmware                                 : 7.18-0 (33556)
----------------------------------------------------------------------
Logical device information
----------------------------------------------------------------------
Logical Device number 0
   Logical Device name                      : data
   RAID level                               : 5
   Status of Logical Device                 : Degraded
   Size                                     : 1906394 MB
----------------------------------------------------------------------
Physical Device information
----------------------------------------------------------------------
      Device #0
         Device is a Hard drive
         State                              : Online
         Reported Channel,Device(T:L)       : 0,0(0:0)
         Vendor                             : WDC
         Model                              : WD1003FBYZ
         Total Size                         : 953869 MB
      Device #1
         Device is a Hard drive
         State                              : Ready
         Reported Channel,Device(T:L)       : 0,1(1:0)
         Model                              : WD1003FBYZ
         Total Size                         : 953869 MB
      Device #2
         Device is an Enclosure services device
         Reported Channel,Device(T:L)       : 2,0(0:0)
"""

MAC_LIST = """AppleRAID sets (1 found)
===============================================================================
Name:                 Media
Unique ID:            8A1B2C3D-1111-2222-3333-444455556666
Type:                 Mirror
Status:               Degraded
Size:                 999.9 GB (999860912128 Bytes)
Rebuild:              manual
Device Node:          disk6
-------------------------------------------------------------------------------
#  DevNode   UUID                                  Status     Size
-------------------------------------------------------------------------------
0  disk4s2   11111111-AAAA-BBBB-CCCC-000000000001  Online     999860912128
1  disk5s2   11111111-AAAA-BBBB-CCCC-000000000002  Failed     999860912128
===============================================================================
"""


class ParserTests(unittest.TestCase):
    def test_storcli(self):
        [c] = parse_storcli_json(STORCLI)
        self.assertEqual(c["model"], "PERC H730P Mini")
        self.assertEqual(c["status"], "Optimal")
        self.assertEqual(c["battery"]["type"], "CacheVault")
        self.assertEqual(c["virtual_drives"][0]["id"], "0")
        self.assertEqual(c["virtual_drives"][0]["level"], "raid1")
        self.assertTrue(c["virtual_drives"][0]["healthy"])
        pds = {p["id"]: p for p in c["physical_drives"]}
        self.assertTrue(pds["32:2"]["unconfigured"])
        self.assertTrue(pds["32:3"]["hot_spare"])
        self.assertEqual(pds["32:0"]["state"], "Online")
        self.assertEqual(parse_storcli_json("not json"), [])

    def test_ssacli(self):
        [c] = parse_ssacli_config(SSACLI)
        parse_ssacli_status(SSACLI_STATUS, [c])
        self.assertEqual(c["index"], 0)
        self.assertEqual(c["serial"], "PDNLH0BRH8V2DV")
        self.assertEqual(c["arrays"], ["A"])
        self.assertEqual(c["virtual_drives"][0]["level"], "raid1")
        self.assertTrue(c["virtual_drives"][0]["healthy"])
        pds = {p["id"]: p for p in c["physical_drives"]}
        self.assertTrue(pds["1I:1:3"]["unconfigured"])
        self.assertTrue(pds["1I:1:4"]["hot_spare"])
        self.assertFalse(pds["1I:1:1"]["unconfigured"])
        self.assertEqual(c["battery"]["state"], "OK")

    def test_arcconf(self):
        c = parse_arcconf_config(ARCCONF, 1)
        self.assertEqual(c["model"], "Adaptec ASR8805")
        vd = c["virtual_drives"][0]
        self.assertEqual((vd["name"], vd["level"], vd["state"], vd["healthy"]), ("data", "raid5", "Degraded", False))
        self.assertEqual([p["id"] for p in c["physical_drives"]], ["0,0", "0,1"])  # enclosure skipped
        self.assertTrue(c["physical_drives"][1]["unconfigured"])
        self.assertEqual(c["physical_drives"][0]["model"], "WDC WD1003FBYZ")

    def test_mac_appleraid(self):
        [s] = parse_mac_appleraid_list(MAC_LIST)
        self.assertEqual((s["name"], s["level"], s["state"], s["device"]), ("Media", "Mirror", "Degraded", "disk6"))
        self.assertEqual(s["size_bytes"], 999860912128)
        self.assertEqual([m["device"] for m in s["members"]], ["disk4s2", "disk5s2"])
        self.assertEqual(s["members"][1]["state"], "Failed")


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.os = mock.patch.object(raid_service, "_os_key", return_value="linux").start()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(RaidService, "_candidate_map", return_value={
            "/dev/sdb": {"device": "/dev/sdb", "available": True},
            "/dev/sdc": {"device": "/dev/sdc", "available": True},
            "/dev/sda": {"device": "/dev/sda", "available": False, "reason": "Operating system disk"},
        }).start()
        mock.patch.object(raid_service.shutil, "which", return_value="/sbin/mdadm").start()
        self.run_mock = mock.patch.object(raid_service, "_run").start()

    def test_create_rejects_bad_confirm_and_system_disk(self):
        with self.assertRaisesRegex(ValueError, "Confirmation"):
            RaidService.software_create("data", "raid1", ["/dev/sdb", "/dev/sdc"], confirm="nope")
        with self.assertRaisesRegex(ValueError, "Operating system disk"):
            RaidService.software_create("data", "raid1", ["/dev/sda", "/dev/sdb"], confirm="data")
        with self.assertRaisesRegex(ValueError, "at least 3"):
            RaidService.software_create("data", "raid5", ["/dev/sdb", "/dev/sdc"], confirm="data")
        with self.assertRaisesRegex(ValueError, "Invalid device"):
            RaidService.software_create("data", "raid1", ["/dev/sdb; rm -rf /", "/dev/sdc"], confirm="data")
        self.run_mock.assert_not_called()

    def test_create_without_root_returns_command(self):
        mock.patch.object(raid_service, "_is_privileged", return_value=False).start()
        mock.patch.object(RaidService, "_next_md_name", return_value="md0").start()
        res = RaidService.software_create("data", "raid1", ["/dev/sdb", "/dev/sdc"], filesystem="ext4", confirm="data")
        self.assertTrue(res["requires_terminal"])
        self.assertIn("sudo /sbin/mdadm --create /dev/md0", res["command"])
        self.assertIn("--level=1 --raid-devices=2 /dev/sdb /dev/sdc", res["command"])
        self.assertIn("mkfs.ext4", res["command"])
        self.run_mock.assert_not_called()

    def test_controller_create_requires_unconfigured_drives(self):
        ctrl = {"id": "storcli:0", "model": "PERC", "arrays": [], **parse_storcli_json(STORCLI)[0]}
        mock.patch.object(RaidService, "_hw_tools", return_value={"storcli": "/opt/storcli64"}).start()
        mock.patch.object(RaidService, "_scan_controllers", return_value=[ctrl]).start()
        mock.patch.object(raid_service, "_is_privileged", return_value=False).start()
        with self.assertRaisesRegex(ValueError, "not unconfigured"):
            RaidService.controller_action("storcli:0", "create_vd", drives=["32:0"], level="raid0", confirm="CREATE")
        with self.assertRaisesRegex(ValueError, "VD0"):
            RaidService.controller_action("storcli:0", "delete_vd", vd="0", confirm="yes")
        res = RaidService.controller_action("storcli:0", "create_vd", drives=["32:2"], level="raid0", confirm="CREATE")
        self.assertEqual(res["command"], "sudo /opt/storcli64 /c0 add vd type=raid0 drives=32:2")
        res = RaidService.controller_action("storcli:0", "locate_start", drives=["32:1"])
        self.assertEqual(res["command"], "sudo /opt/storcli64 /c0/e32/s1 start locate")


if __name__ == "__main__":
    unittest.main()
