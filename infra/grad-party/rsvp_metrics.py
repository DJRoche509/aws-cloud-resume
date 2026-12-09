#!/usr/bin/env python3
"""Print aggregate-only RSVP planning metrics from the private RSVP table."""

import argparse
import json
import sys
import time
from datetime import datetime, timezone


def summarize(items):
    total = len(items)
    responded_items = [
        item for item in items if item.get("rsvpStatus") in ("attending", "declined")
    ]
    attending_items = [
        item for item in responded_items if item.get("rsvpStatus") == "attending"
    ]
    declined_count = sum(item.get("rsvpStatus") == "declined" for item in responded_items)
    verified_emails = sum(item.get("emailVerified") is True for item in responded_items)
    dietary_notes = sum(
        isinstance(item.get("dietaryNotes"), str) and bool(item["dietaryNotes"].strip())
        for item in attending_items
    )
    music_items = [
        item
        for item in attending_items
        if item.get("musicRequestsOptIn") is True
    ]
    song_count = sum(
        len(item.get("musicRequests", []))
        for item in music_items
        if isinstance(item.get("musicRequests"), list)
    )
    maximum_capacity = sum(
        item.get("maxPartySize", 0)
        for item in items
        if isinstance(item.get("maxPartySize"), int)
        and not isinstance(item.get("maxPartySize"), bool)
    )
    attending_headcount = sum(
        item.get("partySize", 0)
        for item in attending_items
        if isinstance(item.get("partySize"), int)
        and not isinstance(item.get("partySize"), bool)
        and item.get("partySize", 0) >= 1
    )
    response_count = len(responded_items)

    return {
        "active_invitations": total,
        "responses_received": response_count,
        "responses_pending": total - response_count,
        "response_rate_percent": round(response_count * 100 / total, 1) if total else 0.0,
        "attending_invitations": len(attending_items),
        "declined_invitations": declined_count,
        "attending_headcount_including_invitees": attending_headcount,
        "maximum_invited_capacity": maximum_capacity,
        "verified_email_count_among_responses": verified_emails,
        "pending_email_verifications": sum(bool(item.get("pendingEmail")) for item in items),
        "attending_guests_with_dietary_or_accessibility_notes": dietary_notes,
        "attending_guests_requesting_music": len(music_items),
        "total_song_requests": song_count,
    }


def load_active_rsvps(table_name, region, profile, as_of):
    import boto3
    from boto3.dynamodb.conditions import Attr

    session = boto3.Session(profile_name=profile, region_name=region)
    table = session.resource("dynamodb").Table(table_name)
    names = {
        "#expires": "expiresAt",
        "#status": "rsvpStatus",
        "#party": "partySize",
        "#maximum": "maxPartySize",
        "#verified": "emailVerified",
        "#pending": "pendingEmail",
        "#notes": "dietaryNotes",
        "#music_opt_in": "musicRequestsOptIn",
        "#music_requests": "musicRequests",
    }
    projection = (
        "#expires, #status, #party, #maximum, #verified, #pending, "
        "#notes, #music_opt_in, #music_requests"
    )
    items = []
    response = table.scan(
        ProjectionExpression=projection,
        ExpressionAttributeNames=names,
        FilterExpression=Attr("expiresAt").gt(as_of),
        ConsistentRead=False,
    )
    items.extend(response.get("Items", []))
    while response.get("LastEvaluatedKey"):
        response = table.scan(
            ProjectionExpression=projection,
            ExpressionAttributeNames=names,
            FilterExpression=Attr("expiresAt").gt(as_of),
            ConsistentRead=False,
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        items.extend(response.get("Items", []))
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", default="grad-party-rsvps")
    parser.add_argument("--region", default="us-east-2")
    parser.add_argument("--profile", help="AWS profile for the authorized read-only operator.")
    args = parser.parse_args()

    try:
        from botocore.exceptions import BotoCoreError
    except ImportError:
        print(
            "Unable to read aggregate RSVP metrics: boto3 is required. "
            "Install the AWS SDK in the private virtual environment.",
            file=sys.stderr,
        )
        return 1

    try:
        items = load_active_rsvps(
            args.table,
            args.region,
            args.profile,
            int(time.time()),
        )
    except ImportError:
        print(
            "Unable to read aggregate RSVP metrics: boto3 is required. "
            "Install the AWS SDK in the private virtual environment.",
            file=sys.stderr,
        )
        return 1
    except BotoCoreError as error:
        print(
            f"Unable to read aggregate RSVP metrics ({error}). "
            "Check the AWS profile and read-only table permissions.",
            file=sys.stderr,
        )
        return 1

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "table": args.table,
        "metrics": summarize(items),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
