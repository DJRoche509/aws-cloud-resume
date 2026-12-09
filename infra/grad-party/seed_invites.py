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
from urllib.parse import parse_qs, quote, urlsplit

def _read_invites(path):
    '''
    Read a private JSON list containing stable IDs, names, and party-size limits.
    '''
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("The invite input file must be private (mode 600 or stricter).")
    invitations = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(invitations, list) or not 1 <= len(invitations) <= 100:
        raise ValueError("Provide a JSON list containing between 1 and 100 invitations.")

    normalized = []
    seen_ids = set()
    for index, invitation in enumerate(invitations, 1):
        if not isinstance(invitation, dict):
            raise ValueError(f"Invitation {index} must be a JSON object.")
        allowed_fields = {"guestId", "name", "maxPartySize"}
        if set(invitation) - allowed_fields:
            raise ValueError(
                f"Invitation {index} may contain only guestId, name, and maxPartySize; "
                "keep contact details and RSVP notes out of seed JSON."
            )
        guest_id = invitation.get("guestId")
        name = invitation.get("name")
        maximum = invitation.get("maxPartySize")
        try:
            guest_id = str(uuid.UUID(str(guest_id).strip()))
        except (ValueError, AttributeError):
            raise ValueError(f"Invitation {index} needs a valid guestId UUID.")
        if guest_id in seen_ids:
            raise ValueError(f"Invitation {index} repeats a guestId.")
        seen_ids.add(guest_id)
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name.strip()) > 120
            or any(ord(char) < 32 for char in name)
        ):
            raise ValueError(f"Invitation {index} has an invalid name.")
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 6:
            raise ValueError(f"Invitation {index} maxPartySize must be a whole number from 1 to 6.")
        normalized.append(
            {
                "guestId": guest_id,
                "name": name.strip(),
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
    '''
    Generate invitation records and private links for each invitation.
    @param invitations: A list of normalized invitation dictionaries
    @param base_url: The base URL for the invitation links
    @param expires_at: The expiration timestamp for the invitations
    @return: A tuple containing a list of invitation records and a list of private links
    '''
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
                "hostGuestId": invitation["guestId"],
                "invitedName": invitation["name"],
                "maxPartySize": invitation["maxPartySize"],
                "createdAt": int(datetime.now(timezone.utc).timestamp()),
                "expiresAt": expires_at,
            }
        )
        private_links.append(
            {
                "guestId": invitation["guestId"],
                "name": invitation["name"],
                "rsvpId": rsvp_id,
                "createdAt": records[-1]["createdAt"],
                "expiresAt": expires_at,
                "maxPartySize": invitation["maxPartySize"],
                "status": "new_pending",
                "inviteUrl": (
                    f"{base_url}#invite={quote(token, safe='')}&rsvpId={rsvp_id}"
                ),
            }
        )
    return records, private_links


def _read_manifest(path, base_url):
    if not path.exists():
        return []
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("The invite manifest must be private (mode 600 or stricter).")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("version") != 2:
        raise ValueError(
            "The existing invite file is not a version 2 manifest. Keep it private and "
            "migrate/reissue links deliberately before seeding."
        )
    entries = manifest.get("invitations")
    if not isinstance(entries, list):
        raise ValueError("The invite manifest has an invalid invitations list.")

    normalized = []
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("The invite manifest contains an invalid entry.")
        try:
            guest_id = str(uuid.UUID(str(entry["guestId"])))
            rsvp_id = str(uuid.UUID(str(entry["rsvpId"])))
        except (KeyError, ValueError, AttributeError) as error:
            raise ValueError("The invite manifest contains an invalid guest or RSVP ID.") from error
        invite_url = entry.get("inviteUrl")
        name = entry.get("name")
        maximum = entry.get("maxPartySize")
        created_at = entry.get("createdAt")
        expires_at = entry.get("expiresAt")
        status = entry.get("status")
        parsed = urlsplit(invite_url) if isinstance(invite_url, str) else None
        fragment = parse_qs(parsed.fragment) if parsed else {}
        token = fragment.get("invite", [""])[0]
        if (
            guest_id in seen_ids
            or not isinstance(name, str)
            or not name.strip()
            or isinstance(maximum, bool)
            or not isinstance(maximum, int)
            or not 1 <= maximum <= 6
            or isinstance(created_at, bool)
            or not isinstance(created_at, int)
            or isinstance(expires_at, bool)
            or not isinstance(expires_at, int)
            or status not in ("new_pending", "update_pending", "active")
            or parsed is None
            or parsed.scheme != "https"
            or parsed.netloc != urlsplit(base_url).netloc
            or parsed.path != urlsplit(base_url).path
            or parsed.query
            or fragment.get("rsvpId") != [rsvp_id]
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token)
        ):
            raise ValueError("The invite manifest contains an invalid or duplicate invitation.")
        seen_ids.add(guest_id)
        normalized.append(
            {
                "guestId": guest_id,
                "name": name.strip(),
                "rsvpId": rsvp_id,
                "createdAt": created_at,
                "expiresAt": expires_at,
                "maxPartySize": maximum,
                "status": status,
                "inviteUrl": invite_url,
            }
        )
    return normalized


def _build_seed_plan(invitations, base_url, expires_at, previous_entries):
    entries_by_id = {entry["guestId"]: entry for entry in previous_entries}
    new_invitations = [
        invitation for invitation in invitations
        if invitation["guestId"] not in entries_by_id
    ]
    new_records, new_links = _make_items(new_invitations, base_url, expires_at)
    new_by_id = {entry["guestId"]: (record, entry) for record, entry in zip(new_records, new_links)}
    planned_entries = {entry["guestId"]: dict(entry) for entry in previous_entries}
    operations = []

    for invitation in invitations:
        guest_id = invitation["guestId"]
        if guest_id in new_by_id:
            record, entry = new_by_id[guest_id]
            planned_entries[guest_id] = entry
            operations.append({"entry": entry, "record": record, "kind": "new"})
            continue

        entry = dict(entries_by_id[guest_id])
        token = parse_qs(urlsplit(entry["inviteUrl"]).fragment)["invite"][0]
        changed = (
            entry["name"] != invitation["name"]
            or entry["maxPartySize"] != invitation["maxPartySize"]
            or entry["expiresAt"] != expires_at
        )
        entry.update(
            {
                "name": invitation["name"],
                "maxPartySize": invitation["maxPartySize"],
                "expiresAt": expires_at,
            }
        )
        planned_entries[guest_id] = entry
        if changed and entry["status"] == "active":
            entry["status"] = "update_pending"
        if changed or entry["status"] in ("new_pending", "update_pending"):
            operations.append(
                {
                    "entry": entry,
                    "record": {
                        "inviteTokenHash": hashlib.sha256(token.encode("ascii")).hexdigest(),
                        "rsvpId": entry["rsvpId"],
                        "hostGuestId": guest_id,
                        "invitedName": entry["name"],
                        "maxPartySize": entry["maxPartySize"],
                        "createdAt": entry["createdAt"],
                        "expiresAt": entry["expiresAt"],
                    },
                    "kind": "existing",
                }
            )

    for entry in previous_entries:
        if entry["guestId"] not in planned_entries:
            planned_entries[entry["guestId"]] = dict(entry)
        if entry["status"] in ("new_pending", "update_pending") and not any(
            operation["entry"]["guestId"] == entry["guestId"] for operation in operations
        ):
            token = parse_qs(urlsplit(entry["inviteUrl"]).fragment)["invite"][0]
            operations.append(
                {
                    "entry": planned_entries[entry["guestId"]],
                    "record": {
                        "inviteTokenHash": hashlib.sha256(token.encode("ascii")).hexdigest(),
                        "rsvpId": entry["rsvpId"],
                        "hostGuestId": entry["guestId"],
                        "invitedName": entry["name"],
                        "maxPartySize": entry["maxPartySize"],
                        "createdAt": entry["createdAt"],
                        "expiresAt": entry["expiresAt"],
                    },
                    "kind": "existing",
                }
            )

    return operations, {"version": 2, "invitations": list(planned_entries.values())}


def _write_manifest(path, manifest):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
        raise ValueError("The invite output directory must be private (mode 700 or stricter).")
    if path.exists() and stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("The invite manifest must be private (mode 600 or stricter).")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".invite-manifest-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(manifest, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _transaction_for_operation(client, table_name, operation):
    from boto3.dynamodb.types import TypeSerializer

    serializer = TypeSerializer()
    record = operation["record"]
    key = {"inviteTokenHash": {"S": record["inviteTokenHash"]}}
    current = client.get_item(TableName=table_name, Key=key, ConsistentRead=True).get("Item")
    if current is None:
        if operation["entry"]["status"] != "new_pending":
            raise ValueError(
                f"Existing invitation {operation['entry']['guestId']} is missing from DynamoDB; "
                "refusing to recreate or rotate its link."
            )
        return {
            "Put": {
                "TableName": table_name,
                "Item": {name: serializer.serialize(value) for name, value in record.items()},
                "ConditionExpression": "attribute_not_exists(inviteTokenHash)",
            }
        }

    stored_rsvp_id = current.get("rsvpId", {}).get("S")
    stored_guest_id = current.get("hostGuestId", {}).get("S")
    if stored_rsvp_id != record["rsvpId"] or stored_guest_id not in (None, record["hostGuestId"]):
        raise ValueError("The invitation manifest conflicts with an existing DynamoDB record.")

    names = {
        "#key": "inviteTokenHash",
        "#guest": "hostGuestId",
        "#invited_name": "invitedName",
        "#maximum": "maxPartySize",
        "#expires": "expiresAt",
        "#party_size": "partySize",
    }
    values = {
        ":guest": serializer.serialize(record["hostGuestId"]),
        ":name": serializer.serialize(record["invitedName"]),
        ":maximum": serializer.serialize(record["maxPartySize"]),
        ":expires": serializer.serialize(record["expiresAt"]),
    }
    return {
        "Update": {
            "TableName": table_name,
            "Key": key,
            "UpdateExpression": (
                "SET #guest = :guest, #invited_name = :name, #maximum = :maximum, #expires = :expires"
            ),
            "ConditionExpression": (
                "attribute_exists(#key) AND "
                "(attribute_not_exists(#party_size) OR #party_size <= :maximum)"
            ),
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
        }
    }


def seed_invites(table_name, operations, manifest, output_path, region, endpoint, profile, dry_run):
    new_count = sum(operation["kind"] == "new" for operation in operations)
    update_count = len(operations) - new_count
    if dry_run:
        print(f"Dry run: {new_count} new invitation(s), {update_count} existing invitation update(s).")
        print("No DynamoDB writes or manifest changes were made.")
        return

    import boto3

    session = boto3.Session(profile_name=profile, region_name=region)
    client = session.client("dynamodb", endpoint_url=endpoint)
    if len(operations) > 100:
        raise ValueError("DynamoDB transactions support at most 100 invitations per run.")
    transaction = [
        _transaction_for_operation(client, table_name, operation)
        for operation in operations
    ]

    _write_manifest(output_path, manifest)
    if transaction:
        client.transact_write_items(TransactItems=transaction)
    for entry in manifest["invitations"]:
        if entry["status"] in ("new_pending", "update_pending"):
            entry["status"] = "active"
    _write_manifest(output_path, manifest)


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
        help="Private v2 invite manifest; retain it to preserve the same links on later runs.",
    )
    parser.add_argument("--region", default="us-east-2")
    parser.add_argument(
        "--profile",
        help="Optional AWS profile for the authenticated operator role (prefer temporary SSO credentials).",
    )
    parser.add_argument("--endpoint-url", help="Optional DynamoDB endpoint for local development.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and show counts without writing.")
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
        previous_entries = _read_manifest(args.output, base_url)
        operations, manifest = _build_seed_plan(
            invitations, base_url, args.expires_at, previous_entries
        )
        seed_invites(
            args.table,
            operations,
            manifest,
            args.output,
            args.region,
            args.endpoint_url,
            args.profile,
            args.dry_run,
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

    if not args.dry_run:
        print(f"Processed {len(operations)} invitation change(s); private manifest saved to {args.output}.")
        print("The manifest preserves existing invite links. Share each only with its intended guest.")
    print("Never add the private manifest or guest data to Git.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
