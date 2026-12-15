import hashlib
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MAX_BODY_BYTES = 8192
MAX_NOTE_LENGTH = 500
MAX_NAME_LENGTH = 120
MAX_EMAIL_LENGTH = 254
MAX_MUSIC_REQUESTS = 3
MAX_SONG_NAME_LENGTH = 150
MAX_ARTIST_NAME_LENGTH = 120
EMAIL_COOLDOWN_SECONDS = 300
RECOVERY_COOLDOWN_SECONDS = 900
ACCESS_TOKEN_TTL_SECONDS = 1800
COOLDOWN_TTL_SECONDS = 2592000
NO_REPLY_NOTICE = "This is an automated message; replies are not monitored."
INVITE_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RSVP_ID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

try:
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:
    AWS_OPERATION_ERRORS = ()
else:
    AWS_OPERATION_ERRORS = (BotoCoreError, ClientError)

HANDLED_OPERATION_ERRORS = AWS_OPERATION_ERRORS + (
    KeyError,
    RuntimeError,
    TypeError,
    ValueError,
)


def _json_default(value):
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise TypeError("Non-integral DynamoDB numbers are not supported in API responses.")
        return int(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable.")


def _db_int(value):
    """boto3's DynamoDB resource returns numbers as Decimal; treat whole ones as int."""
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    return value


class InvalidRequest(ValueError):
    pass


def _response(status_code, payload):
    return {
        "statusCode": status_code,
        "headers": {
            "content-type": "application/json; charset=utf-8",
            "cache-control": "no-store",
            "access-control-allow-origin": os.environ.get(
                "ALLOWED_ORIGIN", "https://resume.jdroche.com"
            ),
            "vary": "origin",
        },
        "body": json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            default=_json_default,
        ),
    }


def _route(event):
    request_context = event.get("requestContext") or {}
    http = request_context.get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "").upper()
    path = event.get("rawPath") or event.get("path") or ""
    return method, path.split("?", 1)[0].rstrip("/") or "/"


def _error_code(error):
    response = getattr(error, "response", {})
    if isinstance(response, dict):
        error_details = response.get("Error", {})
        if isinstance(error_details, dict):
            code = error_details.get("Code")
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", code):
                return code
    return type(error).__name__


def _is_conditional_failure(error):
    response = getattr(error, "response", {})
    return (
        isinstance(response, dict)
        and response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"
    )


def _parse_json_body(event):
    headers = {
        str(key).lower(): value
        for key, value in (event.get("headers") or {}).items()
        if isinstance(key, str)
    }
    content_type = str(headers.get("content-type", "")).split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise InvalidRequest("Submit the form as JSON.")

    if event.get("isBase64Encoded"):
        raise InvalidRequest("The request body format is not supported.")

    body = event.get("body")
    if not isinstance(body, str) or len(body.encode("utf-8")) > MAX_BODY_BYTES:
        raise InvalidRequest("The request body is missing or too large.")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as error:
        raise InvalidRequest("The request body must be valid JSON.") from error
    if not isinstance(payload, dict):
        raise InvalidRequest("The request body must be a JSON object.")
    return payload


def _clean_text(value, label, maximum, allow_newlines=False):
    if not isinstance(value, str):
        raise InvalidRequest(f"{label} is required.")
    value = value.strip()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise InvalidRequest(f"{label} contains unsupported characters.") from error
    if not value or len(value) > maximum:
        raise InvalidRequest(f"{label} must be between 1 and {maximum} characters.")
    for character in value:
        if ord(character) < 32 and not (allow_newlines and character in "\n\t"):
            raise InvalidRequest(f"{label} contains unsupported characters.")
    return value


def _clean_email(value):
    if not isinstance(value, str):
        raise InvalidRequest("Email is required.")
    email = value.strip()
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.fullmatch(email):
        raise InvalidRequest("Enter a valid email address.")
    return email


def _email_lookup(email):
    return email.strip().casefold()


def _is_unexpired(record, now_epoch, attribute="expiresAt"):
    try:
        return int(record.get(attribute, 0)) > now_epoch
    except (TypeError, ValueError):
        return False


def _validated_submission(payload, invited_party):
    name = _clean_text(payload.get("name"), "Name", MAX_NAME_LENGTH)
    attendance = payload.get("attendance")
    if attendance not in ("attending", "declined"):
        raise InvalidRequest("Choose whether you can attend.")

    party_size = payload.get("partySize")
    if isinstance(party_size, bool) or not isinstance(party_size, int):
        raise InvalidRequest("Party size must be a whole number.")

    maximum_party_size = _db_int(invited_party.get("maxPartySize"))
    if (
        isinstance(maximum_party_size, bool)
        or not isinstance(maximum_party_size, int)
        or not 1 <= maximum_party_size <= 6
    ):
        raise RuntimeError("The invitation has invalid party-size configuration.")

    if attendance == "attending":
        if not 1 <= party_size <= min(maximum_party_size, 6):
            raise InvalidRequest(
                f"Party size must be between 1 and {min(maximum_party_size, 6)} for this invitation."
            )
    elif party_size != 0:
        raise InvalidRequest("Party size must be zero when declining.")

    note = payload.get("dietaryNotes", "")
    if not isinstance(note, str):
        raise InvalidRequest("Dietary or accessibility notes must be text.")
    note = note.strip()
    try:
        note.encode("utf-8")
    except UnicodeEncodeError as error:
        raise InvalidRequest("Notes contain unsupported characters.") from error
    if len(note) > MAX_NOTE_LENGTH:
        raise InvalidRequest(f"Notes must be no more than {MAX_NOTE_LENGTH} characters.")
    for character in note:
        if ord(character) < 32 and character not in "\n\t":
            raise InvalidRequest("Notes contain unsupported characters.")

    music_requests_opt_in = payload.get("musicRequestsOptIn", False)
    if not isinstance(music_requests_opt_in, bool):
        raise InvalidRequest("Choose whether you want to request songs.")
    music_requests = payload.get("musicRequests", [])
    if not isinstance(music_requests, list) or len(music_requests) > MAX_MUSIC_REQUESTS:
        raise InvalidRequest(f"You can request up to {MAX_MUSIC_REQUESTS} songs.")
    if music_requests_opt_in and not music_requests:
        raise InvalidRequest("Add at least one complete song request or choose No.")
    if not music_requests_opt_in and music_requests:
        raise InvalidRequest("Song requests must be empty when you choose No.")

    clean_music_requests = []
    for request in music_requests:
        if not isinstance(request, dict) or set(request) != {"songName", "artist"}:
            raise InvalidRequest("Each song request needs a song name and artist.")
        clean_music_requests.append(
            {
                "songName": _clean_text(
                    request["songName"], "Song name", MAX_SONG_NAME_LENGTH
                ),
                "artist": _clean_text(
                    request["artist"], "Artist name", MAX_ARTIST_NAME_LENGTH
                ),
            }
        )

    return {
        "name": name,
        "email": _clean_email(payload.get("email")),
        "attendance": attendance,
        "partySize": party_size,
        "dietaryNotes": note,
        "musicRequestsOptIn": music_requests_opt_in,
        "musicRequests": clean_music_requests,
    }


def _resolve_location(ssm, now):
    release_value = os.environ.get("VENUE_RELEASE_AT_UTC", "2027-01-01T00:00:00Z")
    try:
        release_at = datetime.fromisoformat(release_value.replace("Z", "+00:00"))
    except ValueError as error:
        raise RuntimeError("Venue release time is not valid RFC3339.") from error
    if release_at.tzinfo is None:
        raise RuntimeError("Venue release time must include a timezone.")

    if now < release_at.astimezone(timezone.utc):
        return os.environ.get("VENUE_PRE_RELEASE", "North Bethesda, MD"), False

    parameter_name = os.environ["VENUE_PARAMETER_NAME"]
    parameter = ssm.get_parameter(Name=parameter_name, WithDecryption=True)
    value = parameter.get("Parameter", {}).get("Value")
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError("The full venue address parameter is empty.")
    return value.strip(), True


def _pre_release_location():
    return os.environ.get("VENUE_PRE_RELEASE", "North Bethesda, MD")


def _venue_response():
    # Public endpoint: always the city only, before and after the release time.
    # The full address is returned only to authenticated invitees (see _get_rsvp).
    return _response(
        200,
        {"location": _pre_release_location(), "fullAddressReleased": False},
    )


def _invitee_venue(ssm, now):
    if ssm is None:
        return _pre_release_location(), False
    try:
        return _resolve_location(ssm, now)
    except AWS_OPERATION_ERRORS as error:
        logger.error("Invitee venue lookup failed (%s)", _error_code(error))
    except RuntimeError as error:
        logger.error("Invitee venue configuration error (%s)", type(error).__name__)
    return _pre_release_location(), False


def _persist_rsvp(table, token_hash, submission, now_epoch, expires_at):
    table.update_item(
        Key={"inviteTokenHash": token_hash},
        UpdateExpression=(
            "SET #name = :name, #status = :status, #party = :party, "
            "#notes = :notes, #music_opt_in = :music_opt_in, "
            "#music_requests = :music_requests, #updated = :updated, #expires = :expires"
        ),
        ConditionExpression="attribute_exists(#token_hash)",
        ExpressionAttributeNames={
            "#token_hash": "inviteTokenHash",
            "#name": "name",
            "#status": "rsvpStatus",
            "#party": "partySize",
            "#notes": "dietaryNotes",
            "#music_opt_in": "musicRequestsOptIn",
            "#music_requests": "musicRequests",
            "#updated": "updatedAt",
            "#expires": "expiresAt",
        },
        ExpressionAttributeValues={
            ":name": submission["name"],
            ":status": submission["attendance"],
            ":party": submission["partySize"],
            ":notes": submission["dietaryNotes"],
            ":music_opt_in": submission["musicRequestsOptIn"],
            ":music_requests": submission["musicRequests"],
            ":updated": now_epoch,
            ":expires": expires_at,
        },
    )


def _claim_email_slot(table, token_hash, now_epoch):
    try:
        table.update_item(
            Key={"inviteTokenHash": token_hash},
            UpdateExpression="SET #last_attempt = :now, #email_status = :pending",
            ConditionExpression=(
                "attribute_exists(#token_hash) AND "
                "(attribute_not_exists(#last_attempt) OR #last_attempt <= :cutoff)"
            ),
            ExpressionAttributeNames={
                "#token_hash": "inviteTokenHash",
                "#last_attempt": "lastEmailAttemptAt",
                "#email_status": "lastEmailStatus",
            },
            ExpressionAttributeValues={
                ":now": now_epoch,
                ":cutoff": now_epoch - EMAIL_COOLDOWN_SECONDS,
                ":pending": "pending",
            },
        )
    except AWS_OPERATION_ERRORS as error:
        if _is_conditional_failure(error):
            return False
        logger.error("Email rate-limit check failed (%s)", _error_code(error))
        return None
    return True


def _set_email_status(table, token_hash, email_status, now_epoch):
    try:
        table.update_item(
            Key={"inviteTokenHash": token_hash},
            UpdateExpression="SET #email_status = :status, #last_attempt = :now",
            ConditionExpression="attribute_exists(#token_hash)",
            ExpressionAttributeNames={
                "#token_hash": "inviteTokenHash",
                "#email_status": "lastEmailStatus",
                "#last_attempt": "lastEmailAttemptAt",
            },
            ExpressionAttributeValues={":status": email_status, ":now": now_epoch},
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("Email status update failed (%s)", _error_code(error))


def _claim_access_cooldown(access_table, cooldown_key, now_epoch, cooldown_seconds):
    try:
        access_table.update_item(
            Key={"tokenHash": cooldown_key},
            UpdateExpression="SET #last_attempt = :now, #expires = :expires",
            ConditionExpression=(
                "attribute_not_exists(#last_attempt) OR #last_attempt <= :cutoff"
            ),
            ExpressionAttributeNames={
                "#last_attempt": "lastAttemptAt",
                "#expires": "expiresAt",
            },
            ExpressionAttributeValues={
                ":now": now_epoch,
                ":cutoff": now_epoch - cooldown_seconds,
                ":expires": now_epoch + COOLDOWN_TTL_SECONDS,
            },
        )
    except AWS_OPERATION_ERRORS as error:
        if _is_conditional_failure(error):
            return False
        logger.error("Email cooldown check failed (%s)", _error_code(error))
        return None
    return True


def _issue_access_token(access_table, invite_token_hash, rsvp_id, purpose, now_epoch):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    access_table.put_item(
        Item={
            "tokenHash": token_hash,
            "inviteTokenHash": invite_token_hash,
            "rsvpId": rsvp_id,
            "purpose": purpose,
            "expiresAt": now_epoch + ACCESS_TOKEN_TTL_SECONDS,
        },
        ConditionExpression="attribute_not_exists(tokenHash)",
    )
    return token, token_hash


def _delete_access_token(access_table, token_hash):
    try:
        access_table.delete_item(Key={"tokenHash": token_hash})
    except AWS_OPERATION_ERRORS as error:
        logger.error("Access token cleanup failed (%s)", _error_code(error))


def _clear_pending_email(table, invite_token_hash, expected_token_hash=None):
    names = {
        "#token_hash": "inviteTokenHash",
        "#pending_email": "pendingEmail",
        "#pending_lookup": "pendingEmailLookup",
        "#pending_hash": "pendingEmailTokenHash",
        "#pending_expires": "pendingEmailExpiresAt",
    }
    values = {}
    condition = "attribute_exists(#token_hash)"
    if expected_token_hash:
        condition += " AND #pending_hash = :expected_hash"
        values[":expected_hash"] = expected_token_hash
    arguments = {
        "Key": {"inviteTokenHash": invite_token_hash},
        "UpdateExpression": (
            "REMOVE #pending_email, #pending_lookup, #pending_hash, #pending_expires"
        ),
        "ConditionExpression": condition,
        "ExpressionAttributeNames": names,
    }
    if values:
        arguments["ExpressionAttributeValues"] = values
    try:
        table.update_item(**arguments)
    except AWS_OPERATION_ERRORS as error:
        if not _is_conditional_failure(error):
            logger.error("Pending email cleanup failed (%s)", _error_code(error))


def _start_email_verification(
    table, access_table, ses, token_hash, invited_party, email, now_epoch
):
    current_email = invited_party.get("email") or invited_party.get("invitationEmail")
    pending_email = invited_party.get("pendingEmail")
    pending_expiry = invited_party.get("pendingEmailExpiresAt", 0)

    if isinstance(current_email, str) and _email_lookup(current_email) == _email_lookup(email):
        if pending_email:
            _clear_pending_email(
                table,
                token_hash,
                invited_party.get("pendingEmailTokenHash"),
            )
        return "unchanged"

    if (
        pending_email == email
        and isinstance(_db_int(pending_expiry), int)
        and _db_int(pending_expiry) > now_epoch
    ):
        return "pending"
    if access_table is None:
        return "failed"

    target_hash = hashlib.sha256(_email_lookup(email).encode("utf-8")).hexdigest()
    cooldown = _claim_access_cooldown(
        access_table,
        f"COOLDOWN#VERIFY#{target_hash}",
        now_epoch,
        EMAIL_COOLDOWN_SECONDS,
    )
    if cooldown is False:
        return "rate_limited"
    if cooldown is None:
        return "failed"

    rsvp_id = invited_party.get("rsvpId")
    if not isinstance(rsvp_id, str):
        return "failed"
    expires_at = now_epoch + ACCESS_TOKEN_TTL_SECONDS
    access_token = None
    access_token_hash = None
    try:
        access_token, access_token_hash = _issue_access_token(
            access_table,
            token_hash,
            rsvp_id,
            "email-verification",
            now_epoch,
        )
        table.update_item(
            Key={"inviteTokenHash": token_hash},
            UpdateExpression=(
                "SET #pending_email = :email, #pending_lookup = :lookup, "
                "#pending_hash = :hash, #pending_expires = :expires, "
                "#verification_attempt = :now"
            ),
            ConditionExpression=(
                "attribute_exists(#token_hash) AND "
                "(attribute_not_exists(#verification_attempt) OR "
                "#verification_attempt <= :cutoff)"
            ),
            ExpressionAttributeNames={
                "#token_hash": "inviteTokenHash",
                "#pending_email": "pendingEmail",
                "#pending_lookup": "pendingEmailLookup",
                "#pending_hash": "pendingEmailTokenHash",
                "#pending_expires": "pendingEmailExpiresAt",
                "#verification_attempt": "lastEmailVerificationAt",
            },
            ExpressionAttributeValues={
                ":email": email,
                ":lookup": _email_lookup(email),
                ":hash": access_token_hash,
                ":expires": expires_at,
                ":now": now_epoch,
                ":cutoff": now_epoch - EMAIL_COOLDOWN_SECONDS,
            },
        )
    except AWS_OPERATION_ERRORS as error:
        if not _is_conditional_failure(error):
            logger.error("Email verification request failed (%s)", _error_code(error))
        if access_token_hash:
            _delete_access_token(access_table, access_token_hash)
        return "rate_limited" if _is_conditional_failure(error) else "failed"

    verification_url = (
        "https://resume.jdroche.com/grad-party/#verify-email="
        f"{access_token}"
    )
    try:
        ses.send_email(
            FromEmailAddress=os.environ["SES_FROM_EMAIL"],
            Destination={"ToAddresses": [email]},
            Content={
                "Simple": {
                    "Subject": {
                        "Data": "Verify your graduation party email",
                        "Charset": "UTF-8",
                    },
                    "Body": {
                        "Text": {
                            "Data": (
                                "Use this secure link to verify your email address "
                                "for your graduation party RSVP:\n\n"
                                f"{verification_url}\n\n"
                                "This link expires in 30 minutes. If you did not "
                                "request this change, you can ignore this message.\n\n"
                                f"{NO_REPLY_NOTICE}"
                            ),
                            "Charset": "UTF-8",
                        }
                    },
                }
            },
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("Email verification message failed (%s)", _error_code(error))
        _clear_pending_email(table, token_hash, access_token_hash)
        _delete_access_token(access_table, access_token_hash)
        return "failed"
    except KeyError as error:
        logger.error("Email verification configuration failed (%s)", type(error).__name__)
        _clear_pending_email(table, token_hash, access_token_hash)
        _delete_access_token(access_table, access_token_hash)
        return "failed"
    return "sent"


def _confirmation_text(name, attendance, party_size, location):
    attendance_text = "Attending" if attendance == "attending" else "Unable to attend"
    party_text = str(party_size) if attendance == "attending" else "0"
    attire_line = (
        "Attire: Cocktail. Classy and elevated: dressy, celebratory looks encouraged.\n"
        if attendance == "attending"
        else ""
    )
    return (
        f"Hi {name},\n\n"
        "Thanks for letting me know. I've saved your graduation party RSVP:\n\n"
        f"Response: {attendance_text}\n"
        f"Party size: {party_text}\n\n"
        "WGU MSCS AIML Graduation Party\n"
        "Saturday, January 2, 2027, 7:00-11:30 PM Eastern\n"
        f"Location: {location}\n\n"
        f"{attire_line}\n"
        "If you need to change your response, please use your personal invitation link.\n"
        "Can't find it? Request a fresh secure link, sent to this verified email address:\n"
        "https://resume.jdroche.com/grad-party/#recovery-view\n\n"
        "I look forward to celebrating with you!\n\n"
        f"{NO_REPLY_NOTICE}\n"
    )


def _send_confirmation(
    table, ssm, ses, token_hash, invited_party, submission, now, force=False
):
    recipient = invited_party.get("email") or invited_party.get("invitationEmail")
    if invited_party.get("emailVerified") is not True or not isinstance(recipient, str):
        return "verification_required"

    now_epoch = int(now.timestamp())
    if not force:
        email_status = _claim_email_slot(table, token_hash, now_epoch)
        if email_status is False:
            previous_status = invited_party.get("lastEmailStatus")
            if previous_status == "sent":
                return "recently_sent"
            if previous_status == "failed":
                return "failed"
            return "pending"
        if email_status is None:
            return "not_confirmed"

    try:
        location, _ = _resolve_location(ssm, now)
        ses.send_email(
            FromEmailAddress=os.environ["SES_FROM_EMAIL"],
            Destination={"ToAddresses": [recipient]},
            Content={
                "Simple": {
                    "Subject": {
                        "Data": "Your graduation party RSVP is saved",
                        "Charset": "UTF-8",
                    },
                    "Body": {
                        "Text": {
                            "Data": _confirmation_text(
                                submission["name"],
                                submission["attendance"],
                                submission["partySize"],
                                location,
                            ),
                            "Charset": "UTF-8",
                        }
                    },
                }
            },
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("RSVP confirmation email failed (%s)", _error_code(error))
        email_status = "failed"
    except (KeyError, RuntimeError) as error:
        logger.error("RSVP confirmation configuration failed (%s)", type(error).__name__)
        email_status = "failed"
    else:
        email_status = "sent"

    _set_email_status(table, token_hash, email_status, now_epoch)
    return email_status


def _save_rsvp(
    payload, table, access_table, ssm, ses, token_hash, invited_party, now
):
    try:
        expires_at = int(invited_party["expiresAt"])
        rsvp_id = invited_party["rsvpId"]
        if not isinstance(rsvp_id, str) or not RSVP_ID_PATTERN.fullmatch(rsvp_id):
            raise ValueError("Invalid invitation record.")
        if int(now.timestamp()) >= expires_at:
            return _response(410, {"error": "This invitation is no longer active."})
        submission = _validated_submission(payload, invited_party)
    except InvalidRequest as error:
        return _response(400, {"error": str(error)})
    except (KeyError, TypeError, ValueError, RuntimeError) as error:
        logger.error("Invitation record is invalid (%s)", type(error).__name__)
        return _response(503, {"error": "This invitation could not be processed. Please contact the host."})

    now_epoch = int(now.timestamp())
    try:
        _persist_rsvp(table, token_hash, submission, now_epoch, expires_at)
    except AWS_OPERATION_ERRORS as error:
        if _is_conditional_failure(error):
            return _response(403, {"error": "This invitation link is invalid or has expired."})
        logger.error("RSVP save failed (%s)", _error_code(error))
        return _response(503, {"error": "We couldn't save your RSVP right now. Please try again later."})

    email_update = _start_email_verification(
        table,
        access_table,
        ses,
        token_hash,
        invited_party,
        submission["email"],
        now_epoch,
    )
    confirmation_email = _send_confirmation(
        table,
        ssm,
        ses,
        token_hash,
        invited_party,
        submission,
        now,
    )
    return _response(
        200,
        {
            "saved": True,
            "rsvpId": rsvp_id,
            "confirmationEmail": confirmation_email,
            "emailUpdate": email_update,
            "emailVerified": invited_party.get("emailVerified") is True,
        },
    )


def _submit_rsvp(event, table, access_table, ssm, ses, now):
    try:
        payload = _parse_json_body(event)
    except InvalidRequest as error:
        return _response(400, {"error": str(error)})

    token = payload.get("inviteToken")
    if not isinstance(token, str) or not INVITE_TOKEN_PATTERN.fullmatch(token):
        return _response(403, {"error": "This invitation link is invalid or has expired."})
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    try:
        result = table.get_item(
            Key={"inviteTokenHash": token_hash},
            ConsistentRead=True,
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("Invitation lookup failed (%s)", _error_code(error))
        return _response(503, {"error": "We couldn't save your RSVP right now. Please try again later."})

    invited_party = result.get("Item")
    if not isinstance(invited_party, dict):
        return _response(403, {"error": "This invitation link is invalid or has expired."})
    return _save_rsvp(
        payload,
        table,
        access_table,
        ssm,
        ses,
        token_hash,
        invited_party,
        now,
    )


def _bearer_token(event):
    headers = {
        str(key).lower(): value
        for key, value in (event.get("headers") or {}).items()
        if isinstance(key, str)
    }
    authorization = headers.get("authorization")
    if not isinstance(authorization, str):
        return ""
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer":
        return ""
    token = token.strip()
    return token if INVITE_TOKEN_PATTERN.fullmatch(token) else ""


def _authorized_party(token, rsvp_id, table, access_table, now_epoch):
    if not token or not RSVP_ID_PATTERN.fullmatch(rsvp_id):
        return None, "invalid"
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()

    try:
        direct_result = table.get_item(
            Key={"inviteTokenHash": token_hash},
            ConsistentRead=True,
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("RSVP authorization lookup failed (%s)", _error_code(error))
        return None, "error"

    direct_item = direct_result.get("Item")
    if isinstance(direct_item, dict):
        if (
            direct_item.get("rsvpId") == rsvp_id
            and _is_unexpired(direct_item, now_epoch)
        ):
            return direct_item, "ok"
        return None, "invalid"

    try:
        access_result = access_table.get_item(
            Key={"tokenHash": token_hash},
            ConsistentRead=True,
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("RSVP access-token lookup failed (%s)", _error_code(error))
        return None, "error"

    access_item = access_result.get("Item")
    if (
        not isinstance(access_item, dict)
        or access_item.get("purpose") != "recovery"
        or access_item.get("rsvpId") != rsvp_id
        or not _is_unexpired(access_item, now_epoch)
    ):
        return None, "invalid"

    invite_token_hash = access_item.get("inviteTokenHash")
    if not isinstance(invite_token_hash, str):
        return None, "invalid"
    try:
        party_result = table.get_item(
            Key={"inviteTokenHash": invite_token_hash},
            ConsistentRead=True,
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("Recovered RSVP lookup failed (%s)", _error_code(error))
        return None, "error"
    party = party_result.get("Item")
    if (
        not isinstance(party, dict)
        or party.get("rsvpId") != rsvp_id
        or not _is_unexpired(party, now_epoch)
    ):
        return None, "invalid"
    return party, "ok"


def _rsvp_view(party, now_epoch):
    verification_pending = bool(
        party.get("pendingEmail")
        and _is_unexpired(party, now_epoch, "pendingEmailExpiresAt")
    )
    return {
        "rsvpId": party["rsvpId"],
        "saved": "rsvpStatus" in party,
        "name": party.get("name", party.get("invitedName", "")),
        "email": party.get("email", party.get("invitationEmail", "")),
        "emailVerified": party.get("emailVerified", False),
        "pendingEmail": party.get("pendingEmail", ""),
        "emailVerificationPending": verification_pending,
        "attendance": party.get("rsvpStatus", ""),
        "partySize": party.get("partySize", 1),
        "dietaryNotes": party.get("dietaryNotes", ""),
        "musicRequestsOptIn": party.get("musicRequestsOptIn", False),
        "musicRequests": party.get("musicRequests", []),
        "maxPartySize": party["maxPartySize"],
    }


def _get_rsvp(event, table, access_table, now, ssm=None):
    path = _route(event)[1]
    rsvp_id = path.removeprefix("/rsvps/")
    party, status = _authorized_party(
        _bearer_token(event),
        rsvp_id,
        table,
        access_table,
        int(now.timestamp()),
    )
    if status == "error":
        return _response(503, {"error": "We couldn't load your RSVP. Please try again later."})
    if party is None:
        return _response(404, {"error": "This RSVP link is invalid or has expired."})
    view = _rsvp_view(party, int(now.timestamp()))
    view["location"], view["fullAddressReleased"] = _invitee_venue(ssm, now)
    return _response(200, view)


def _update_rsvp(event, table, access_table, ssm, ses, now):
    try:
        payload = _parse_json_body(event)
    except InvalidRequest as error:
        return _response(400, {"error": str(error)})

    path = _route(event)[1]
    rsvp_id = path.removeprefix("/rsvps/")
    party, status = _authorized_party(
        _bearer_token(event),
        rsvp_id,
        table,
        access_table,
        int(now.timestamp()),
    )
    if status == "error":
        return _response(503, {"error": "We couldn't save your RSVP right now. Please try again later."})
    if party is None:
        return _response(404, {"error": "This RSVP link is invalid or has expired."})
    return _save_rsvp(
        payload,
        table,
        access_table,
        ssm,
        ses,
        party["inviteTokenHash"],
        party,
        now,
    )


def _verify_email(event, table, access_table, ssm, ses, now):
    try:
        payload = _parse_json_body(event)
    except InvalidRequest as error:
        return _response(400, {"error": str(error)})
    token = payload.get("verificationToken")
    if not isinstance(token, str) or not INVITE_TOKEN_PATTERN.fullmatch(token):
        return _response(400, {"error": "This verification link is invalid or has expired."})

    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    now_epoch = int(now.timestamp())
    try:
        access_result = access_table.get_item(
            Key={"tokenHash": token_hash},
            ConsistentRead=True,
        )
        access_item = access_result.get("Item")
        if (
            not isinstance(access_item, dict)
            or access_item.get("purpose") != "email-verification"
            or not _is_unexpired(access_item, now_epoch)
        ):
            return _response(410, {"error": "This verification link is invalid or has expired."})

        invite_token_hash = access_item.get("inviteTokenHash")
        party_result = table.get_item(
            Key={"inviteTokenHash": invite_token_hash},
            ConsistentRead=True,
        )
        party = party_result.get("Item")
        if (
            not isinstance(party, dict)
            or party.get("rsvpId") != access_item.get("rsvpId")
            or party.get("pendingEmailTokenHash") != token_hash
            or not _is_unexpired(party, now_epoch, "pendingEmailExpiresAt")
            or not _is_unexpired(party, now_epoch)
        ):
            return _response(410, {"error": "This verification link is invalid or has expired."})

        pending_email = party.get("pendingEmail")
        if not isinstance(pending_email, str):
            return _response(410, {"error": "This verification link is invalid or has expired."})
        table.update_item(
            Key={"inviteTokenHash": invite_token_hash},
            UpdateExpression=(
                "SET #email = :email, #email_lookup = :lookup, #email_verified = :verified, "
                "#updated = :now REMOVE #pending_email, #pending_lookup, "
                "#pending_hash, #pending_expires"
            ),
            ConditionExpression=(
                "attribute_exists(#token_hash) AND #pending_hash = :hash AND "
                "#pending_expires > :now AND #expires > :now"
            ),
            ExpressionAttributeNames={
                "#token_hash": "inviteTokenHash",
                "#email": "email",
                "#email_lookup": "emailLookup",
                "#email_verified": "emailVerified",
                "#updated": "updatedAt",
                "#pending_email": "pendingEmail",
                "#pending_lookup": "pendingEmailLookup",
                "#pending_hash": "pendingEmailTokenHash",
                "#pending_expires": "pendingEmailExpiresAt",
                "#expires": "expiresAt",
            },
            ExpressionAttributeValues={
                ":email": pending_email,
                ":lookup": _email_lookup(pending_email),
                ":verified": True,
                ":now": now_epoch,
                ":hash": token_hash,
            },
        )
    except AWS_OPERATION_ERRORS as error:
        if _is_conditional_failure(error):
            return _response(410, {"error": "This verification link is invalid or has expired."})
        logger.error("Email verification failed (%s)", _error_code(error))
        return _response(503, {"error": "We couldn't verify this email right now. Please try again."})

    _delete_access_token(access_table, token_hash)
    verified_party = {
        **party,
        "email": pending_email,
        "emailLookup": _email_lookup(pending_email),
        "emailVerified": True,
    }
    confirmation_email = "verification_required"
    if (
        isinstance(party.get("name"), str)
        and party.get("rsvpStatus") in ("attending", "declined")
        and isinstance(_db_int(party.get("partySize")), int)
        and not isinstance(_db_int(party.get("partySize")), bool)
    ):
        try:
            confirmation_email = _send_confirmation(
                table,
                ssm,
                ses,
                invite_token_hash,
                verified_party,
                {
                    "name": party["name"],
                    "attendance": party["rsvpStatus"],
                    "partySize": party["partySize"],
                },
                now,
                force=True,
            )
        except HANDLED_OPERATION_ERRORS as error:
            logger.error("Verified RSVP confirmation failed (%s)", type(error).__name__)
            confirmation_email = "failed"
    return _response(
        200,
        {"verified": True, "confirmationEmail": confirmation_email},
    )


def _recovery_response():
    return _response(
        202,
        {
            "message": (
                "If this email matches an active invitation, we'll send a secure "
                "link to access it."
            )
        },
    )


def _request_recovery(event, table, access_table, ses, now):
    try:
        payload = _parse_json_body(event)
        email = _clean_email(payload.get("email"))
    except InvalidRequest as error:
        return _response(400, {"error": str(error)})

    now_epoch = int(now.timestamp())
    normalized_email = _email_lookup(email)
    email_hash = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()
    cooldown = _claim_access_cooldown(
        access_table,
        f"COOLDOWN#RECOVERY#{email_hash}",
        now_epoch,
        RECOVERY_COOLDOWN_SECONDS,
    )
    if cooldown is False:
        return _recovery_response()
    if cooldown is None:
        return _response(503, {"error": "Recovery is temporarily unavailable. Please try again later."})

    try:
        result = table.query(
            IndexName="EmailLookup",
            KeyConditionExpression="emailLookup = :email",
            ExpressionAttributeValues={":email": normalized_email},
            ProjectionExpression="inviteTokenHash",
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("RSVP recovery lookup failed (%s)", _error_code(error))
        return _recovery_response()

    links = []
    access_hashes = []
    recipient = None
    for result_item in result.get("Items", []):
        invite_token_hash = result_item.get("inviteTokenHash")
        if not isinstance(invite_token_hash, str):
            continue
        try:
            party_result = table.get_item(
                Key={"inviteTokenHash": invite_token_hash},
                ConsistentRead=True,
            )
        except AWS_OPERATION_ERRORS as error:
            logger.error("RSVP recovery record lookup failed (%s)", _error_code(error))
            for created_hash in access_hashes:
                _delete_access_token(access_table, created_hash)
            return _recovery_response()
        party = party_result.get("Item")
        if (
            not isinstance(party, dict)
            or party.get("emailVerified") is not True
            or party.get("emailLookup") != normalized_email
            or not _is_unexpired(party, now_epoch)
        ):
            continue

        rsvp_id = party.get("rsvpId")
        stored_email = party.get("email")
        if not isinstance(rsvp_id, str) or not isinstance(stored_email, str):
            continue
        try:
            access_token, access_token_hash = _issue_access_token(
                access_table,
                invite_token_hash,
                rsvp_id,
                "recovery",
                now_epoch,
            )
        except AWS_OPERATION_ERRORS as error:
            logger.error("Recovery link creation failed (%s)", _error_code(error))
            for created_hash in access_hashes:
                _delete_access_token(access_table, created_hash)
            return _recovery_response()
        access_hashes.append(access_token_hash)
        recipient = recipient or stored_email
        links.append(
            f"{party.get('invitedName', 'Your invitation')}: "
            "https://resume.jdroche.com/grad-party/"
            f"#access={access_token}&rsvpId={rsvp_id}"
        )

    if not links:
        return _recovery_response()

    try:
        ses.send_email(
            FromEmailAddress=os.environ["SES_FROM_EMAIL"],
            Destination={"ToAddresses": [recipient]},
            Content={
                "Simple": {
                    "Subject": {
                        "Data": "Your graduation party RSVP access link",
                        "Charset": "UTF-8",
                    },
                    "Body": {
                        "Text": {
                            "Data": (
                                "Use the secure link below to view or update your "
                                "graduation party RSVP. Each link expires in 30 minutes.\n\n"
                                + "\n\n".join(links)
                                + "\n\nIf you did not request these links, you can ignore this message."
                                + f"\n\n{NO_REPLY_NOTICE}"
                            ),
                            "Charset": "UTF-8",
                        }
                    },
                }
            },
        )
    except AWS_OPERATION_ERRORS as error:
        logger.error("RSVP recovery email failed (%s)", _error_code(error))
        for access_hash in access_hashes:
            _delete_access_token(access_table, access_hash)
        # A delivery failure must not become an email-address existence oracle.
        return _recovery_response()
    except KeyError as error:
        logger.error("RSVP recovery configuration failed (%s)", type(error).__name__)
        for access_hash in access_hashes:
            _delete_access_token(access_table, access_hash)
        return _recovery_response()
    return _recovery_response()


def handle_event(event, table=None, access_table=None, ssm=None, ses=None, now=None):
    method, path = _route(event)
    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    if method == "GET" and path == "/venue":
        return _venue_response()
    if method == "POST" and path == "/rsvps":
        if table is None or ssm is None or ses is None:
            return _response(503, {"error": "The RSVP service is temporarily unavailable."})
        return _submit_rsvp(event, table, access_table, ssm, ses, current_time)
    if method == "POST" and path == "/rsvps/verify-email":
        if table is None or access_table is None or ssm is None or ses is None:
            return _response(503, {"error": "Email verification is temporarily unavailable."})
        return _verify_email(event, table, access_table, ssm, ses, current_time)
    if method == "POST" and path == "/rsvp-recovery":
        if table is None or access_table is None or ses is None:
            return _response(503, {"error": "Recovery is temporarily unavailable. Please try again later."})
        return _request_recovery(event, table, access_table, ses, current_time)
    if method == "GET" and path.startswith("/rsvps/"):
        if table is None or access_table is None:
            return _response(503, {"error": "RSVP details are temporarily unavailable."})
        if not RSVP_ID_PATTERN.fullmatch(path.removeprefix("/rsvps/")):
            return _response(404, {"error": "Not found."})
        return _get_rsvp(event, table, access_table, current_time, ssm)
    if method == "PUT" and path.startswith("/rsvps/"):
        if table is None or access_table is None or ssm is None or ses is None:
            return _response(503, {"error": "The RSVP service is temporarily unavailable."})
        if not RSVP_ID_PATTERN.fullmatch(path.removeprefix("/rsvps/")):
            return _response(404, {"error": "Not found."})
        return _update_rsvp(event, table, access_table, ssm, ses, current_time)
    if path in ("/rsvps", "/venue"):
        return _response(405, {"error": "This method is not available."})
    if path.startswith("/rsvps/") and RSVP_ID_PATTERN.fullmatch(path.removeprefix("/rsvps/")):
        return _response(405, {"error": "This method is not available."})
    return _response(404, {"error": "Not found."})


def lambda_handler(event, context):
    try:
        method, path = _route(event)
        if method == "GET" and path == "/venue":
            return handle_event(event)

        supported = (
            (method == "POST" and path in ("/rsvps", "/rsvps/verify-email", "/rsvp-recovery"))
            or (method in ("GET", "PUT") and path.startswith("/rsvps/"))
        )
        if not supported:
            return handle_event(event)

        import boto3

        dynamodb = boto3.resource("dynamodb")
        table = dynamodb.Table(os.environ["RSVP_TABLE_NAME"])
        access_table = dynamodb.Table(os.environ["ACCESS_TABLE_NAME"])
        needs_venue = (
            method in ("PUT", "GET") and path.startswith("/rsvps/")
        ) or path in ("/rsvps", "/rsvps/verify-email")
        needs_email = (
            method in ("PUT", "POST")
            and path in ("/rsvps", "/rsvps/verify-email", "/rsvp-recovery")
        )
        ssm = boto3.client("ssm") if needs_venue else None
        ses = boto3.client("sesv2") if needs_email else None
        return handle_event(
            event,
            table=table,
            access_table=access_table,
            ssm=ssm,
            ses=ses,
        )
    except HANDLED_OPERATION_ERRORS as error:
        logger.error("Request processing failed (%s)", type(error).__name__)
        return _response(503, {"error": "The RSVP service is temporarily unavailable. Please try again later."})
