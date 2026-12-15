import json
import sys
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lambda"))
import app


class FakeAwsError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeTable:
    def __init__(self, item):
        self.item = deepcopy(item)
        self.updated = []

    def get_item(self, **kwargs):
        if kwargs["Key"]["inviteTokenHash"] != self.item["inviteTokenHash"]:
            return {}
        return {"Item": deepcopy(self.item)}

    def query(self, **kwargs):
        if self.item.get("emailLookup") == kwargs["ExpressionAttributeValues"][":email"]:
            return {"Items": [{"inviteTokenHash": self.item["inviteTokenHash"]}]}
        return {"Items": []}

    def update_item(self, **kwargs):
        values = kwargs.get("ExpressionAttributeValues", {})
        names = kwargs["ExpressionAttributeNames"]
        expression = kwargs["UpdateExpression"]
        if "#last_attempt" in kwargs["ExpressionAttributeNames"] and ":cutoff" in values:
            cutoff = values[":cutoff"]
            last_attempt = self.item.get("lastEmailAttemptAt")
            if last_attempt is not None and last_attempt > cutoff:
                raise FakeAwsError("ConditionalCheckFailedException")
        elif "#verification_attempt" in names:
            cutoff = values[":cutoff"]
            last_attempt = self.item.get("lastEmailVerificationAt")
            if last_attempt is not None and last_attempt > cutoff:
                raise FakeAwsError("ConditionalCheckFailedException")
        elif (
            "#pending_hash = :hash" in kwargs.get("ConditionExpression", "")
            and "#pending_hash" in names
            and ":hash" in values
        ):
            if self.item.get("pendingEmailTokenHash") != values[":hash"]:
                raise FakeAwsError("ConditionalCheckFailedException")
        elif not self.item:
            raise FakeAwsError("ConditionalCheckFailedException")

        set_expression = expression.split("REMOVE", 1)[0].removeprefix("SET").strip()
        if set_expression:
            for assignment in set_expression.split(","):
                left, right = (part.strip() for part in assignment.split("=", 1))
                self.item[names.get(left, left)] = values[right]
        if "REMOVE" in expression:
            removed = expression.split("REMOVE", 1)[1]
            for name in removed.split(","):
                self.item.pop(names.get(name.strip(), name.strip()), None)
        self.updated.append(deepcopy(self.item))


class FakeAccessTable:
    def __init__(self):
        self.items = {}

    def get_item(self, **kwargs):
        item = self.items.get(kwargs["Key"]["tokenHash"])
        return {"Item": deepcopy(item)} if item else {}

    def put_item(self, **kwargs):
        item = kwargs["Item"]
        if item["tokenHash"] in self.items:
            raise FakeAwsError("ConditionalCheckFailedException")
        self.items[item["tokenHash"]] = deepcopy(item)

    def update_item(self, **kwargs):
        key = kwargs["Key"]["tokenHash"]
        values = kwargs["ExpressionAttributeValues"]
        names = kwargs["ExpressionAttributeNames"]
        item = self.items.setdefault(key, {"tokenHash": key})
        if "#last_attempt" in names:
            last_attempt = item.get("lastAttemptAt")
            if last_attempt is not None and last_attempt > values[":cutoff"]:
                raise FakeAwsError("ConditionalCheckFailedException")
        for assignment in kwargs["UpdateExpression"].removeprefix("SET ").split(","):
            left, right = (part.strip() for part in assignment.split("=", 1))
            item[names[left]] = values[right]

    def delete_item(self, **kwargs):
        self.items.pop(kwargs["Key"]["tokenHash"], None)


class FakeSsm:
    def __init__(self, value="11777 Parklawn Drive, Suite 100, North Bethesda, MD 20852"):
        self.value = value
        self.calls = 0

    def get_parameter(self, **kwargs):
        self.calls += 1
        return {"Parameter": {"Value": self.value}}


class FakeSes:
    def __init__(self, fail=False):
        self.messages = []
        self.fail = fail

    def send_email(self, **kwargs):
        if self.fail:
            raise FakeAwsError("MessageRejected")
        self.messages.append(kwargs)


class RsvpHandlerTests(unittest.TestCase):
    def setUp(self):
        self.original_env = dict(app.os.environ)
        app.os.environ.update(
            {
                "ALLOWED_ORIGIN": "https://resume.jdroche.com",
                "SES_FROM_EMAIL": "party@example.com",
                "ACCESS_TABLE_NAME": "grad-party-access-tokens",
                "VENUE_PARAMETER_NAME": "/grad-party/venue/full-address",
                "VENUE_RELEASE_AT_UTC": "2027-01-01T00:00:00Z",
                "VENUE_PRE_RELEASE": "North Bethesda, MD",
            }
        )
        self.token = "A" * 43
        self.token_hash = app.hashlib.sha256(self.token.encode()).hexdigest()
        self.item = {
            "inviteTokenHash": self.token_hash,
            "rsvpId": "12345678-1234-4234-8234-123456789abc",
            "invitedName": "Alex Guest",
            "invitationEmail": "guest@example.com",
            "email": "guest@example.com",
            "emailLookup": "guest@example.com",
            "emailVerified": True,
            "maxPartySize": 3,
            "expiresAt": 1804550400,
        }
        self.table = FakeTable(self.item)
        self.access_table = FakeAccessTable()
        self.ssm = FakeSsm()
        self.ses = FakeSes()
        self.now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)

    def tearDown(self):
        app.os.environ.clear()
        app.os.environ.update(self.original_env)

    def post(self, payload=None):
        body = {
            "inviteToken": self.token,
            "name": "Alex Guest",
            "email": "guest@example.com",
            "attendance": "attending",
            "partySize": 2,
            "dietaryNotes": "Vegetarian",
        }
        if payload:
            body.update(payload)
        return {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/rsvps",
            "headers": {"content-type": "application/json"},
            "body": json.dumps(body),
        }

    def response_body(self, response):
        return json.loads(response["body"])

    def test_saves_rsvp_and_emails_only_seeded_invitation_address(self):
        response = app.handle_event(
            self.post(),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertTrue(body["saved"])
        self.assertEqual(body["confirmationEmail"], "sent")
        self.assertEqual(self.table.item["name"], "Alex Guest")
        self.assertEqual(self.table.item["partySize"], 2)
        self.assertEqual(self.table.item["dietaryNotes"], "Vegetarian")
        self.assertFalse(self.table.item["musicRequestsOptIn"])
        self.assertEqual(self.table.item["musicRequests"], [])
        self.assertEqual(
            self.ses.messages[0]["Destination"]["ToAddresses"],
            ["guest@example.com"],
        )
        self.assertIn(
            "replies are not monitored",
            self.ses.messages[0]["Content"]["Simple"]["Body"]["Text"]["Data"],
        )
        serialized = json.dumps(body)
        self.assertNotIn("guest@example.com", serialized)
        self.assertNotIn("Vegetarian", serialized)

    def test_invalid_token_does_not_save_or_send(self):
        response = app.handle_event(
            self.post({"inviteToken": "B" * 43}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 403)
        self.assertEqual(self.table.updated, [])
        self.assertEqual(self.ses.messages, [])

    def test_music_requests_are_saved_with_and_returned_for_authorized_rsvp(self):
        requests = [
            {"songName": "Dreams", "artist": "Fleetwood Mac"},
            {"songName": "September", "artist": "Earth, Wind & Fire"},
        ]
        saved = app.handle_event(
            self.post(
                {
                    "musicRequestsOptIn": True,
                    "musicRequests": requests,
                }
            ),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(saved["statusCode"], 200)
        self.assertTrue(self.table.item["musicRequestsOptIn"])
        self.assertEqual(self.table.item["musicRequests"], requests)

        retrieved = app.handle_event(
            {
                "requestContext": {"http": {"method": "GET"}},
                "rawPath": f"/rsvps/{self.item['rsvpId']}",
                "headers": {"authorization": f"Bearer {self.token}"},
            },
            table=self.table,
            access_table=self.access_table,
            now=self.now,
        )
        self.assertEqual(retrieved["statusCode"], 200)
        self.assertTrue(self.response_body(retrieved)["musicRequestsOptIn"])
        self.assertEqual(self.response_body(retrieved)["musicRequests"], requests)

    def test_get_rsvp_serializes_dynamodb_decimal_values_as_json_integers(self):
        self.table.item["maxPartySize"] = Decimal("3")
        self.table.item["expiresAt"] = Decimal("1804550400")

        response = app.handle_event(
            {
                "requestContext": {"http": {"method": "GET"}},
                "rawPath": f"/rsvps/{self.item['rsvpId']}",
                "headers": {"authorization": f"Bearer {self.token}"},
            },
            table=self.table,
            access_table=self.access_table,
            now=self.now,
        )

        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["maxPartySize"], 3)
        self.assertIsInstance(body["maxPartySize"], int)

    def test_choosing_no_music_requests_clears_previous_requests(self):
        self.table.item["musicRequestsOptIn"] = True
        self.table.item["musicRequests"] = [
            {"songName": "Dreams", "artist": "Fleetwood Mac"}
        ]
        response = app.handle_event(
            self.post({"musicRequestsOptIn": False, "musicRequests": []}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 200)
        self.assertFalse(self.table.item["musicRequestsOptIn"])
        self.assertEqual(self.table.item["musicRequests"], [])

    def test_invalid_music_requests_are_rejected_before_saving(self):
        valid_request = {"songName": "Dreams", "artist": "Fleetwood Mac"}
        invalid_payloads = [
            {"musicRequestsOptIn": True, "musicRequests": []},
            {
                "musicRequestsOptIn": True,
                "musicRequests": [{"songName": "Dreams", "artist": ""}],
            },
            {
                "musicRequestsOptIn": True,
                "musicRequests": [valid_request] * 4,
            },
            {"musicRequestsOptIn": False, "musicRequests": [valid_request]},
            {
                "musicRequestsOptIn": "yes",
                "musicRequests": [valid_request],
            },
            {
                "musicRequestsOptIn": True,
                "musicRequests": [
                    {"songName": "x" * 151, "artist": "Artist"}
                ],
            },
            {
                "musicRequestsOptIn": True,
                "musicRequests": [
                    {"songName": "Song", "artist": "x" * 121}
                ],
            },
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.table.updated.clear()
                response = app.handle_event(
                    self.post(payload),
                    table=self.table,
                    ssm=self.ssm,
                    ses=self.ses,
                    now=self.now,
                )
                self.assertEqual(response["statusCode"], 400)
                self.assertEqual(self.table.updated, [])

    def test_party_size_cannot_exceed_invitation_allowance(self):
        response = app.handle_event(
            self.post({"partySize": 4}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(self.table.updated, [])

    def test_email_change_without_access_table_preserves_verified_address(self):
        response = app.handle_event(
            self.post({"email": "new-guest@example.com"}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["emailUpdate"], "failed")
        self.assertEqual(self.table.item["email"], "guest@example.com")
        self.assertEqual(
            self.ses.messages[0]["Destination"]["ToAddresses"],
            ["guest@example.com"],
        )

    def test_party_size_allows_six_when_invitation_allows_six(self):
        self.table.item["maxPartySize"] = 6
        response = app.handle_event(
            self.post({"partySize": 6}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.table.item["partySize"], 6)

    def test_party_size_cannot_exceed_six(self):
        self.table.item["maxPartySize"] = 6
        response = app.handle_event(
            self.post({"partySize": 7}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 400)

    def test_email_is_required_for_rsvp(self):
        event = self.post()
        payload = json.loads(event["body"])
        payload.pop("email")
        event["body"] = json.dumps(payload)
        response = app.handle_event(
            event,
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(self.table.updated, [])

    def test_declined_rsvp_requires_zero_party_size(self):
        response = app.handle_event(
            self.post({"attendance": "declined", "partySize": 1}),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 400)

    def test_recent_email_does_not_block_rsvp_update_or_resend(self):
        self.table.item["lastEmailAttemptAt"] = int(self.now.timestamp()) - 10
        self.table.item["lastEmailStatus"] = "sent"
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            response = app.handle_event(
                self.post({"name": "Alex Updated"}),
                table=self.table,
                ssm=self.ssm,
                ses=self.ses,
                now=self.now,
            )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertTrue(body["saved"])
        self.assertEqual(body["confirmationEmail"], "recently_sent")
        self.assertEqual(self.table.item["name"], "Alex Updated")
        self.assertEqual(self.ses.messages, [])

    def test_failed_email_status_is_not_reported_as_sent_during_cooldown(self):
        failing_ses = FakeSes(fail=True)
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            first = app.handle_event(
                self.post(),
                table=self.table,
                ssm=self.ssm,
                ses=failing_ses,
                now=self.now,
            )
            second = app.handle_event(
                self.post({"name": "Alex Updated"}),
                table=self.table,
                ssm=self.ssm,
                ses=failing_ses,
                now=datetime(2026, 12, 20, 12, 0, 10, tzinfo=timezone.utc),
            )
        self.assertEqual(self.response_body(first)["confirmationEmail"], "failed")
        self.assertEqual(self.response_body(second)["confirmationEmail"], "failed")
        self.assertEqual(len(failing_ses.messages), 0)

    def test_repeat_submission_updates_same_rsvp_without_email_spam(self):
        first = app.handle_event(
            self.post(),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        later = datetime(2026, 12, 20, 12, 0, 10, tzinfo=timezone.utc)
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            second = app.handle_event(
                self.post({"name": "Alex Updated"}),
                table=self.table,
                ssm=self.ssm,
                ses=self.ses,
                now=later,
            )
        self.assertEqual(self.response_body(first)["rsvpId"], self.response_body(second)["rsvpId"])
        self.assertEqual(self.response_body(second)["confirmationEmail"], "recently_sent")
        self.assertEqual(len(self.ses.messages), 1)

    def test_email_failure_is_distinguished_from_rsvp_save(self):
        failing_ses = FakeSes(fail=True)
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            response = app.handle_event(
                self.post(),
                table=self.table,
                ssm=self.ssm,
                ses=failing_ses,
                now=self.now,
            )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertTrue(body["saved"])
        self.assertEqual(body["confirmationEmail"], "failed")
        self.assertEqual(self.table.item["rsvpStatus"], "attending")

    def venue_request(self):
        return {"requestContext": {"http": {"method": "GET"}}, "rawPath": "/venue"}

    def rsvp_get(self, token=None):
        return {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": f"/rsvps/{self.item['rsvpId']}",
            "headers": {"authorization": f"Bearer {token or self.token}"},
        }

    def test_dynamodb_decimal_numbers_are_accepted_from_stored_invitations(self):
        from decimal import Decimal

        payload = {
            "name": "Guest Example", "email": "guest@example.com",
            "attendance": "attending", "partySize": 1, "dietaryNotes": "",
            "musicRequestsOptIn": False, "musicRequests": [],
        }
        submission = app._validated_submission(payload, {"maxPartySize": Decimal("2")})
        self.assertEqual(submission["partySize"], 1)
        with self.assertRaises(app.InvalidRequest):
            app._validated_submission({**payload, "partySize": 3}, {"maxPartySize": Decimal("2")})
        self.assertEqual(app._db_int(Decimal("5")), 5)
        self.assertEqual(app._db_int(Decimal("5.5")), Decimal("5.5"))

    def test_confirmation_email_points_to_recovery_and_never_contains_a_token(self):
        text = app._confirmation_text("Guest", "attending", 2, "North Bethesda, MD")
        self.assertIn("https://resume.jdroche.com/grad-party/#recovery-view", text)
        self.assertNotIn("#invite=", text)
        self.assertNotIn("#access=", text)

    def test_confirmation_email_mentions_attire_only_for_attending_guests(self):
        attending = app._confirmation_text("Guest", "attending", 2, "North Bethesda, MD")
        declined = app._confirmation_text("Guest", "declined", 0, "North Bethesda, MD")
        self.assertIn("Attire: Cocktail.", attending)
        self.assertNotIn("Attire", declined)
        self.assertIn("Location: North Bethesda, MD\n\nAttire:", attending)
        self.assertLess(attending.index("Location:"), attending.index("Attire:"))

    def test_public_venue_is_city_only_before_and_after_release(self):
        for moment in (
            self.now,
            datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        ):
            response = app.handle_event(self.venue_request(), ssm=self.ssm, now=moment)
            body = self.response_body(response)
            self.assertEqual(response["statusCode"], 200)
            self.assertEqual(body["location"], "North Bethesda, MD")
            self.assertFalse(body["fullAddressReleased"])
            self.assertEqual(response["headers"]["cache-control"], "no-store")
        self.assertEqual(self.ssm.calls, 0)

    def test_invitee_sees_city_only_before_release(self):
        response = app.handle_event(
            self.rsvp_get(),
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            now=self.now,
        )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["location"], "North Bethesda, MD")
        self.assertFalse(body["fullAddressReleased"])
        self.assertEqual(self.ssm.calls, 0)

    def test_invitee_sees_full_address_after_release(self):
        response = app.handle_event(
            self.rsvp_get(),
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            now=datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["location"], self.ssm.value)
        self.assertTrue(body["fullAddressReleased"])
        self.assertEqual(self.ssm.calls, 1)

    def test_recovery_invitee_sees_full_address_after_release(self):
        release_time = datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
        access_token, _ = app._issue_access_token(
            self.access_table,
            self.token_hash,
            self.item["rsvpId"],
            "recovery",
            int(release_time.timestamp()),
        )
        response = app.handle_event(
            self.rsvp_get(token=access_token),
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            now=release_time,
        )
        body = self.response_body(response)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(body["location"], self.ssm.value)
        self.assertTrue(body["fullAddressReleased"])
        self.assertEqual(self.ssm.calls, 1)

    def test_invalid_token_never_receives_full_address(self):
        response = app.handle_event(
            self.rsvp_get(token="B" * 43),
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            now=datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(response["statusCode"], 404)
        self.assertNotIn(self.ssm.value, response["body"])
        self.assertEqual(self.ssm.calls, 0)

    def test_no_public_rsvp_read_route(self):
        response = app.handle_event(
            {"requestContext": {"http": {"method": "GET"}}, "rawPath": "/rsvps"},
            table=self.table,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 405)

    def test_rsvp_read_and_update_require_and_use_invitation_token(self):
        self.assertEqual(
            app.handle_event(
                {
                    "requestContext": {"http": {"method": "GET"}},
                    "rawPath": f"/rsvps/{self.item['rsvpId']}",
                },
                table=self.table,
                access_table=self.access_table,
                now=self.now,
            )["statusCode"],
            404,
        )
        unauthorized_update = app.handle_event(
            {
                "requestContext": {"http": {"method": "PUT"}},
                "rawPath": f"/rsvps/{self.item['rsvpId']}",
                "headers": {"content-type": "application/json"},
                "body": self.post()["body"],
            },
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(unauthorized_update["statusCode"], 404)
        self.assertEqual(self.table.updated, [])

        initial_music_request = {"songName": "Dreams", "artist": "Fleetwood Mac"}
        created = app.handle_event(
            self.post(
                {
                    "musicRequestsOptIn": True,
                    "musicRequests": [initial_music_request],
                }
            ),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(created["statusCode"], 200)

        read = app.handle_event(
            {
                "requestContext": {"http": {"method": "GET"}},
                "rawPath": f"/rsvps/{self.item['rsvpId']}",
                "headers": {"authorization": f"Bearer {self.token}"},
            },
            table=self.table,
            access_table=self.access_table,
            now=self.now,
        )
        self.assertEqual(self.response_body(read)["name"], "Alex Guest")
        self.assertEqual(self.response_body(read)["email"], "guest@example.com")
        self.assertEqual(
            self.response_body(read)["musicRequests"],
            [initial_music_request],
        )

        payload = json.loads(self.post()["body"])
        payload.pop("inviteToken")
        payload["name"] = "Alex Updated"
        payload["musicRequestsOptIn"] = True
        payload["musicRequests"] = [
            {"songName": "September", "artist": "Earth, Wind & Fire"}
        ]
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            updated = app.handle_event(
                {
                    "requestContext": {"http": {"method": "PUT"}},
                    "rawPath": f"/rsvps/{self.item['rsvpId']}",
                    "headers": {
                        "authorization": f"Bearer {self.token}",
                        "content-type": "application/json",
                    },
                    "body": json.dumps(payload),
                },
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 0, 10, tzinfo=timezone.utc),
            )
        self.assertTrue(self.response_body(updated)["saved"])
        self.assertEqual(self.table.item["name"], "Alex Updated")
        self.assertEqual(
            self.table.item["musicRequests"],
            [{"songName": "September", "artist": "Earth, Wind & Fire"}],
        )

    def test_email_change_is_pending_until_one_time_verification(self):
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            response = app.handle_event(
                self.post({"email": "new@example.net"}),
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=self.now,
            )
            self.assertEqual(self.table.item["email"], "guest@example.com")
            verification_message = next(
                message
                for message in self.ses.messages
                if message["Content"]["Simple"]["Subject"]["Data"]
                == "Verify your graduation party email"
            )
            verification_link = next(
                line
                for line in verification_message["Content"]["Simple"]["Body"]["Text"]["Data"].splitlines()
                if "#verify-email=" in line
            )
            verification_token = parse_qs(urlsplit(verification_link).fragment)["verify-email"][0]
            self.assertEqual(self.table.item["pendingEmail"], "new@example.net")
            verified = app.handle_event(
                {
                    "requestContext": {"http": {"method": "POST"}},
                    "rawPath": "/rsvps/verify-email",
                    "headers": {"content-type": "application/json"},
                    "body": json.dumps({"verificationToken": verification_token}),
                },
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 1, tzinfo=timezone.utc),
            )

        self.assertEqual(self.response_body(response)["emailUpdate"], "sent")
        self.assertEqual(verified["statusCode"], 200)
        self.assertEqual(self.table.item["email"], "new@example.net")
        self.assertTrue(self.table.item["emailVerified"])
        self.assertEqual(self.response_body(verified)["confirmationEmail"], "sent")
        self.assertEqual(
            self.ses.messages[-1]["Destination"]["ToAddresses"],
            ["new@example.net"],
        )
        self.assertNotIn("pendingEmail", self.table.item)
        replayed = app.handle_event(
            {
                "requestContext": {"http": {"method": "POST"}},
                "rawPath": "/rsvps/verify-email",
                "headers": {"content-type": "application/json"},
                "body": json.dumps({"verificationToken": verification_token}),
            },
            table=self.table,
            access_table=self.access_table,
            ssm=self.ssm,
            ses=self.ses,
            now=datetime(2026, 12, 20, 12, 1, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(replayed["statusCode"], 410)

    def test_guest_email_is_collected_and_verified_before_confirmation_or_recovery(self):
        self.table.item.pop("email")
        self.table.item.pop("emailLookup")
        self.table.item.pop("invitationEmail")
        self.table.item["emailVerified"] = False
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            response = app.handle_event(
                self.post({"email": "self-entered@example.net"}),
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=self.now,
            )
            body = self.response_body(response)
            self.assertEqual(response["statusCode"], 200)
            self.assertEqual(body["emailUpdate"], "sent")
            self.assertEqual(body["confirmationEmail"], "verification_required")
            self.assertNotIn("email", self.table.item)
            self.assertEqual(self.table.item["pendingEmail"], "self-entered@example.net")
            self.assertEqual(
                self.ses.messages[0]["Destination"]["ToAddresses"],
                ["self-entered@example.net"],
            )
            verification_message = self.ses.messages[0]
            self.assertIn(
                "replies are not monitored",
                verification_message["Content"]["Simple"]["Body"]["Text"]["Data"],
            )
            verification_link = next(
                line
                for line in verification_message["Content"]["Simple"]["Body"]["Text"]["Data"].splitlines()
                if "#verify-email=" in line
            )
            verification_token = parse_qs(urlsplit(verification_link).fragment)["verify-email"][0]
            verified = app.handle_event(
                {
                    "requestContext": {"http": {"method": "POST"}},
                    "rawPath": "/rsvps/verify-email",
                    "headers": {"content-type": "application/json"},
                    "body": json.dumps({"verificationToken": verification_token}),
                },
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(verified["statusCode"], 200)
        self.assertEqual(self.table.item["email"], "self-entered@example.net")
        self.assertTrue(self.table.item["emailVerified"])
        self.assertEqual(self.response_body(verified)["confirmationEmail"], "sent")
        self.assertEqual(
            self.ses.messages[-1]["Destination"]["ToAddresses"],
            ["self-entered@example.net"],
        )
        recovery_request = {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/rsvp-recovery",
            "headers": {"content-type": "application/json"},
            "body": json.dumps({"email": "SELF-ENTERED@example.net"}),
        }
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            recovered = app.handle_event(
                recovery_request,
                table=self.table,
                access_table=self.access_table,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 2, tzinfo=timezone.utc),
            )
        self.assertEqual(recovered["statusCode"], 202)
        self.assertEqual(
            self.ses.messages[-1]["Destination"]["ToAddresses"],
            ["self-entered@example.net"],
        )
        self.assertIn(
            "access link",
            self.ses.messages[-1]["Content"]["Simple"]["Subject"]["Data"],
        )

    def test_lambda_handler_returns_sanitized_error_for_unexpected_failure(self):
        with patch.object(app, "_route", side_effect=RuntimeError("sensitive details")):
            response = app.lambda_handler({}, None)
        self.assertEqual(response["statusCode"], 503)
        self.assertNotIn("sensitive details", response["body"])

    def test_rate_limited_recovery_link_authorizes_private_rsvp_access(self):
        created = app.handle_event(
            self.post(),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(created["statusCode"], 200)
        self.ses.messages.clear()

        request = {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/rsvp-recovery",
            "headers": {"content-type": "application/json"},
            "body": json.dumps({"email": "GUEST@example.com"}),
        }
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            first = app.handle_event(
                request,
                table=self.table,
                access_table=self.access_table,
                ses=self.ses,
                now=self.now,
            )
            recovery_message = self.ses.messages[-1]
            self.assertIn(
                "replies are not monitored",
                recovery_message["Content"]["Simple"]["Body"]["Text"]["Data"],
            )
            recovery_link = next(
                line for line in recovery_message["Content"]["Simple"]["Body"]["Text"]["Data"].splitlines()
                if "#access=" in line
            )
            fragment = parse_qs(urlsplit(recovery_link.split(": ", 1)[-1]).fragment)
            access_token = fragment["access"][0]
            rsvp_id = fragment["rsvpId"][0]
            recovered = app.handle_event(
                {
                    "requestContext": {"http": {"method": "GET"}},
                    "rawPath": f"/rsvps/{rsvp_id}",
                    "headers": {"authorization": f"Bearer {access_token}"},
                },
                table=self.table,
                access_table=self.access_table,
                now=self.now,
            )
            update_payload = json.loads(self.post()["body"])
            update_payload.pop("inviteToken")
            update_payload["name"] = "Recovered Guest"
            updated = app.handle_event(
                {
                    "requestContext": {"http": {"method": "PUT"}},
                    "rawPath": f"/rsvps/{rsvp_id}",
                    "headers": {
                        "authorization": f"Bearer {access_token}",
                        "content-type": "application/json",
                    },
                    "body": json.dumps(update_payload),
                },
                table=self.table,
                access_table=self.access_table,
                ssm=self.ssm,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 0, 10, tzinfo=timezone.utc),
            )
            second = app.handle_event(
                request,
                table=self.table,
                access_table=self.access_table,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 1, tzinfo=timezone.utc),
            )
            unknown = app.handle_event(
                {
                    **request,
                    "body": json.dumps({"email": "not-invited@example.com"}),
                },
                table=self.table,
                access_table=self.access_table,
                ses=self.ses,
                now=datetime(2026, 12, 20, 12, 2, tzinfo=timezone.utc),
            )

        self.assertEqual(first["statusCode"], 202)
        self.assertEqual(second["statusCode"], 202)
        self.assertEqual(len(self.ses.messages), 1)
        self.assertEqual(self.response_body(recovered)["rsvpId"], self.item["rsvpId"])
        self.assertTrue(self.response_body(updated)["saved"])
        self.assertEqual(self.table.item["name"], "Recovered Guest")
        self.assertEqual(self.response_body(first), self.response_body(unknown))

    def test_recovery_response_does_not_disclose_email_on_delivery_failure(self):
        request = {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/rsvp-recovery",
            "headers": {"content-type": "application/json"},
            "body": json.dumps({"email": "guest@example.com"}),
        }
        with patch.object(app, "AWS_OPERATION_ERRORS", (FakeAwsError,)):
            matched = app.handle_event(
                request,
                table=self.table,
                access_table=self.access_table,
                ses=FakeSes(fail=True),
                now=self.now,
            )
            unmatched = app.handle_event(
                {
                    **request,
                    "body": json.dumps({"email": "not-invited@example.com"}),
                },
                table=self.table,
                access_table=self.access_table,
                ses=FakeSes(fail=True),
                now=datetime(2026, 12, 20, 12, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(matched["statusCode"], unmatched["statusCode"])
        self.assertEqual(self.response_body(matched), self.response_body(unmatched))
        self.assertFalse(any(item.get("purpose") == "recovery" for item in self.access_table.items.values()))

    def test_expired_invitation_is_rejected(self):
        self.table.item["expiresAt"] = int(self.now.timestamp()) - 1
        response = app.handle_event(
            self.post(),
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 410)
        self.assertEqual(self.table.updated, [])

    def test_cors_response_never_reflects_untrusted_origin(self):
        event = self.post()
        event["headers"]["origin"] = "https://attacker.example"
        response = app.handle_event(
            event,
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(
            response["headers"]["access-control-allow-origin"],
            "https://resume.jdroche.com",
        )

    def test_malformed_content_type_is_rejected(self):
        event = self.post()
        event["headers"] = {"content-type": "text/plain"}
        response = app.handle_event(
            event,
            table=self.table,
            ssm=self.ssm,
            ses=self.ses,
            now=self.now,
        )
        self.assertEqual(response["statusCode"], 400)


if __name__ == "__main__":
    unittest.main()
