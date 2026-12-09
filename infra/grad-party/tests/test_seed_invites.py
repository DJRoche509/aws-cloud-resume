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
    GUEST_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    def test_reads_only_private_invite_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invites.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "guestId": self.GUEST_ID,
                            "name": "Guest Example",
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
            {
                "guestId": self.GUEST_ID,
                "name": "Guest Example",
                "maxPartySize": 2,
            }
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
        self.assertEqual(records[0]["hostGuestId"], self.GUEST_ID)
        self.assertNotIn("email", records[0])
        self.assertEqual(fragment["rsvpId"], [records[0]["rsvpId"]])

    def test_guest_email_can_be_omitted_until_the_guest_submits_rsvp(self):
        invitations = [
            {"guestId": self.GUEST_ID, "name": "Guest Example", "maxPartySize": 2}
        ]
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
            {
                "guestId": self.GUEST_ID,
                "name": "Guest Example",
                "maxPartySize": 6,
            }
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

    def test_guest_ids_are_required_and_unique(self):
        invitation = {
            "guestId": self.GUEST_ID,
            "name": "Guest Example",
            "maxPartySize": 1,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invites.json"
            path.write_text(json.dumps([invitation, invitation]), encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "repeats a guestId"):
                seed_invites._read_invites(path)

            path.write_text(json.dumps([{key: value for key, value in invitation.items() if key != "guestId"}]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid guestId UUID"):
                seed_invites._read_invites(path)

    def test_seed_json_rejects_contact_and_rsvp_fields(self):
        invitation = {
            "guestId": self.GUEST_ID,
            "name": "Guest Example",
            "maxPartySize": 1,
            "email": "guest@example.net",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invites.json"
            path.write_text(json.dumps([invitation]), encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "keep contact details"):
                seed_invites._read_invites(path)

    def test_seeding_updates_keep_existing_private_links_and_guest_data(self):
        invitation = {
            "guestId": self.GUEST_ID,
            "name": "Guest Example",
            "maxPartySize": 2,
        }
        _, initial_entries = seed_invites._make_items(
            [invitation],
            "https://resume.jdroche.com/grad-party/",
            1804550400,
        )
        initial_entries[0]["status"] = "active"
        original_link = initial_entries[0]["inviteUrl"]
        updated_invitation = {
            **invitation,
            "name": "Guest Updated",
            "maxPartySize": 3,
        }
        operations, manifest = seed_invites._build_seed_plan(
            [updated_invitation],
            "https://resume.jdroche.com/grad-party/",
            1804550400,
            initial_entries,
        )
        self.assertEqual(len(operations), 1)
        self.assertEqual(operations[0]["kind"], "existing")
        self.assertEqual(operations[0]["entry"]["status"], "update_pending")
        self.assertEqual(manifest["invitations"][0]["inviteUrl"], original_link)
        self.assertEqual(manifest["invitations"][0]["rsvpId"], initial_entries[0]["rsvpId"])
        self.assertEqual(operations[0]["record"]["invitedName"], "Guest Updated")
        self.assertEqual(operations[0]["record"]["maxPartySize"], 3)

        manifest["invitations"][0]["status"] = "active"
        unchanged, _ = seed_invites._build_seed_plan(
            [updated_invitation],
            "https://resume.jdroche.com/grad-party/",
            1804550400,
            manifest["invitations"],
        )
        self.assertEqual(unchanged, [])

    def test_omitting_an_existing_guest_does_not_remove_their_link(self):
        invitation = {
            "guestId": self.GUEST_ID,
            "name": "Guest Example",
            "maxPartySize": 2,
        }
        _, initial_entries = seed_invites._make_items(
            [invitation],
            "https://resume.jdroche.com/grad-party/",
            1804550400,
        )
        initial_entries[0]["status"] = "active"
        operations, manifest = seed_invites._build_seed_plan(
            [],
            "https://resume.jdroche.com/grad-party/",
            1804550400,
            initial_entries,
        )
        self.assertEqual(operations, [])
        self.assertEqual(manifest["invitations"], initial_entries)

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
