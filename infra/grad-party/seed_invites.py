#!/usr/bin/env python3
"""Seed private, one-invite-per-token records and write invitation links locally."""

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def _read_invites(path):
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("The invite input file must be private (mode 600 or stricter).")
    invitations = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(invitations, list) or not 1 <= len(invitations) <= 100:
        raise ValueError("Provide a JSON list containing between 1 and 100 invitations.")

    normalized = []
    for index, invitation in enumerate(invitations, 1):
        if not isinstance(invitation, dict):
            raise ValueError(f"Invitation {index} must be a JSON object.")
        name = invitation.get("name")
        email = invitation.get("email")
        maximum = invitation.get("maxPartySize")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name.strip()) > 120
            or any(ord(char) < 32 for char in name)
        ):
            raise ValueError(f"Invitation {index} has an invalid name.")
        if email is None or (isinstance(email, str) and not email.strip()):
            email = None
        elif (
            not isinstance(email, str)
            or len(email.strip()) > 254
            or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip())
        ):
            raise ValueError(f"Invitation {index} has an invalid email address.")
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 6:
            raise ValueError(f"Invitation {index} maxPartySize must be a whole number from 1 to 6.")
        normalized.append(
            {
                "name": name.strip(),
                "email": email.strip() if email else None,
                "maxPartySize": maximum,
            }
        )
    return normalized


def _validate_base_url(value):
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "resume.jdroche.com"
        or parsed.path.rstrip("/") != "/grad-party"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Base URL must be https://resume.jdroche.com/grad-party/ with no query or fragment.")
    return value.rstrip("/") + "/"


def _make_items(invitations, base_url, expires_at):
    from urllib.parse import quote

    records = []
    private_links = []
    for invitation in invitations:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        rsvp_id = str(uuid.uuid4())
        records.append(
            {
                "inviteTokenHash": token_hash,
                "rsvpId": rsvp_id,
                "invitedName": invitation["name"],
                "maxPartySize": invitation["maxPartySize"],
                "createdAt": int(datetime.now(timezone.utc).timestamp()),
                "expiresAt": expires_at,
            }
        )
        if invitation.get("email"):
            records[-1].update(
                {
                    "invitationEmail": invitation["email"],
                    "email": invitation["email"],
                    "emailLookup": invitation["email"].casefold(),
                    "emailVerified": True,
                }
            )
        private_links.append(
            {
                "name": invitation["name"],
                "inviteUrl": (
                    f"{base_url}#invite={quote(token, safe='')}&rsvpId={rsvp_id}"
                ),
            }
        )
        if invitation.get("email"):
            private_links[-1]["email"] = invitation["email"]
    return records, private_links


def seed_invites(table_name, records, private_links, output_path, region, endpoint, profile):
    output_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(output_path.parent.stat().st_mode) & 0o077:
        raise ValueError("The invite output directory must be private (mode 700 or stricter).")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    file_descriptor = os.open(output_path, flags, 0o600)
    completed = False
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as output:
            json.dump(private_links, output, ensure_ascii=False, indent=2)
            output.write("\n")

        import boto3
        from boto3.dynamodb.types import TypeSerializer

        session = boto3.Session(profile_name=profile, region_name=region)
        client = session.client("dynamodb", endpoint_url=endpoint)
        serializer = TypeSerializer()
        transactions = [
            {
                "Put": {
                    "TableName": table_name,
                    "Item": {key: serializer.serialize(value) for key, value in item.items()},
                    "ConditionExpression": "attribute_not_exists(inviteTokenHash)",
                }
            }
            for item in records
        ]
        client.transact_write_items(TransactItems=transactions)
        completed = True
    finally:
        if not completed:
            output_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Private JSON invite list.")
    parser.add_argument("--table", required=True, help="RSVP DynamoDB table name.")
    parser.add_argument(
        "--base-url",
        default="https://resume.jdroche.com/grad-party/",
        help="Public party page URL used to build the invite links.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).parent / "private" / "invitations.json",
        help="Private output file for invite URLs (created with mode 600; must not exist).",
    )
    parser.add_argument("--region", default="us-east-2")
    parser.add_argument(
        "--profile",
        help="Optional AWS profile for the authenticated operator role (prefer temporary SSO credentials).",
    )
    parser.add_argument("--endpoint-url", help="Optional DynamoDB endpoint for local development.")
    parser.add_argument(
        "--expires-at",
        type=int,
        default=1803945600,
        help="DynamoDB TTL epoch; defaults to March 2, 2027 UTC.",
    )
    args = parser.parse_args()

    try:
        invitations = _read_invites(args.input)
        base_url = _validate_base_url(args.base_url)
        if args.expires_at <= int(datetime.now(timezone.utc).timestamp()):
            raise ValueError("--expires-at must be a future Unix timestamp.")
        records, private_links = _make_items(invitations, base_url, args.expires_at)
        seed_invites(
            args.table,
            records,
            private_links,
            args.output,
            args.region,
            args.endpoint_url,
            args.profile,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Invite seeding failed: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(
            f"Invite seeding failed ({type(error).__name__}). No invite links were printed.",
            file=sys.stderr,
        )
        return 1

    print(f"Seeded {len(records)} invitation(s). Private invite links saved to {args.output}.")
    print("Share each link only with its intended guest; never add the output file to Git.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
