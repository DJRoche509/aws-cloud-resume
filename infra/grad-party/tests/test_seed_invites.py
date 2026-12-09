import hashlib
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import seed_invites


class SeedInviteTests(unittest.TestCase):
    def test_reads_only_private_invite_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invites.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "name": "Guest Example",
                            "email": "guest@example.net",
                            "maxPartySize": 2,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            path.chmod(0o600)
            self.assertEqual(len(seed_invites._read_invites(path)), 1)

            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "must be private"):
                seed_invites._read_invites(path)

    def test_rejects_non_party_invitation_url(self):
        for value in (
            "http://resume.jdroche.com/grad-party/",
            "https://example.com/grad-party/",
            "https://resume.jdroche.com/grad-party/?token=secret",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                seed_invites._validate_base_url(value)

    def test_seed_records_store_only_token_hash_and_keep_uuid_in_invite(self):
        invitations = [
            {"name": "Guest Example", "email": "guest@example.net", "maxPartySize": 2}
        ]
        records, private_links = seed_invites._make_items(
            invitations,
            "https://resume.jdroche.com/grad-party/",
            1804550400,
        )
        invite_url = private_links[0]["inviteUrl"]
        fragment = parse_qs(urlsplit(invite_url).fragment)
        token = fragment["invite"][0]
        self.assertTrue(token)
        self.assertEqual(
            records[0]["inviteTokenHash"],
            hashlib.sha256(token.encode("ascii")).hexdigest(),
        )
        self.assertNotIn(token, json.dumps(records))
        self.assertEqual(str(uuid.UUID(records[0]["rsvpId"])), records[0]["rsvpId"])
        self.assertEqual(records[0]["invitationEmail"], "guest@example.net")
        self.assertEqual(records[0]["email"], "guest@example.net")
        self.assertEqual(records[0]["emailLookup"], "guest@example.net")
        self.assertTrue(records[0]["emailVerified"])
        self.assertEqual(fragment["rsvpId"], [records[0]["rsvpId"]])

    def test_guest_email_can_be_omitted_until_the_guest_submits_rsvp(self):
        invitations = [{"name": "Guest Example", "maxPartySize": 2}]
        records, private_links = seed_invites._make_items(
            invitations,
            "https://resume.jdroche.com/grad-party/",
            1804550400,
        )
        self.assertNotIn("email", records[0])
        self.assertNotIn("invitationEmail", records[0])
        self.assertNotIn("emailLookup", records[0])
        self.assertNotIn("email", private_links[0])
        self.assertNotIn("emailVerified", records[0])

    def test_invitation_party_size_limit_is_one_through_six(self):
        invitations = [
            {"name": "Guest Example", "email": "guest@example.net", "maxPartySize": 6}
        ]
        self.assertEqual(len(seed_invites._make_items(
            invitations,
            "https://resume.jdroche.com/grad-party/",
            1804550400,
        )[0]), 1)
        invitations[0]["maxPartySize"] = 7
        with self.assertRaisesRegex(ValueError, "from 1 to 6"):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "invites.json"
                path.write_text(json.dumps(invitations), encoding="utf-8")
                path.chmod(0o600)
                seed_invites._read_invites(path)

    @unittest.skipUnless(os.name == "posix", "File permission mode is POSIX-specific.")
    def test_private_invitation_file_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "private"
            folder.mkdir(mode=0o700)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    @unittest.skipUnless(os.name == "posix", "File permission mode is POSIX-specific.")
    def test_write_manifest_creates_a_private_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private" / "invitations.json"
            manifest = {"version": 2, "invitations": []}

            seed_invites._write_manifest(path, manifest)

            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), manifest)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
