#!/usr/bin/env python3
"""Prepare stable invite IDs and a minimal private seed JSON from the Guest List sheet."""

import argparse
import json
import os
import stat
import sys
import tempfile
import uuid
from pathlib import Path

MAX_INVITATIONS = 100
ID_HEADER = "Invite ID"
LIMIT_HEADER = "Invitation Party Limit"


def _private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError(f"Output directory must be private (mode 700 or stricter): {path}")


def _reserve_private_file(path):
    _private_directory(path.parent)
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def _load_guest_sheet(workbook_path):
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise RuntimeError(
            "openpyxl is required. Install it in a private virtual environment with "
            "`python -m pip install openpyxl`."
        ) from error

    workbook = load_workbook(workbook_path)
    worksheet = next(
        (sheet for sheet in workbook.worksheets if sheet.title.strip().casefold() == "guest list"),
        None,
    )
    if worksheet is None:
        workbook.close()
        raise ValueError("The workbook must contain a 'Guest List' sheet.")

    header_row = None
    columns = {}
    for row_number in range(1, min(worksheet.max_row, 30) + 1):
        candidate = {
            str(cell.value).strip().casefold(): cell.column
            for cell in worksheet[row_number]
            if cell.value is not None
        }
        if "first name" in candidate and "last name" in candidate:
            header_row = row_number
            columns = candidate
            break
    if header_row is None:
        workbook.close()
        raise ValueError("Could not find First Name and Last Name headers in 'Guest List'.")
    return workbook, worksheet, header_row, columns


def _guest_name(worksheet, row_number, first_column, last_column):
    parts = []
    for column in (first_column, last_column):
        value = worksheet.cell(row_number, column).value
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(f"Guest List row {row_number} has a non-text name.")
        name_part = value.strip()
        if any(ord(character) < 32 for character in name_part):
            raise ValueError(f"Guest List row {row_number} has unsupported name characters.")
        if name_part:
            parts.append(name_part)
    return " ".join(parts)


def _prepare_workbook(input_path, output_path):
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite the prepared workbook: {output_path}")
    workbook, worksheet, header_row, columns = _load_guest_sheet(input_path)
    try:
        id_column = columns.get(ID_HEADER.casefold())
        if id_column is None:
            id_column = worksheet.max_column + 1
            worksheet.cell(header_row, id_column, ID_HEADER)

        limit_column = columns.get(LIMIT_HEADER.casefold())
        if limit_column is None:
            limit_column = worksheet.max_column + 1
            worksheet.cell(header_row, limit_column, LIMIT_HEADER)

        first_column = columns["first name"]
        last_column = columns["last name"]
        ids = set()
        guest_count = 0
        for row_number in range(header_row + 1, worksheet.max_row + 1):
            name = _guest_name(worksheet, row_number, first_column, last_column)
            if not name:
                continue

            guest_id_cell = worksheet.cell(row_number, id_column)
            guest_id = guest_id_cell.value
            if guest_id in (None, ""):
                guest_id = str(uuid.uuid4())
                guest_id_cell.value = guest_id
            try:
                guest_id = str(uuid.UUID(str(guest_id).strip()))
            except (ValueError, AttributeError) as error:
                raise ValueError(f"Guest List row {row_number} has an invalid Invite ID.") from error
            if guest_id in ids:
                raise ValueError(f"Guest List contains a duplicate Invite ID at row {row_number}.")
            ids.add(guest_id)
            guest_id_cell.value = guest_id

            limit_cell = worksheet.cell(row_number, limit_column)
            limit = limit_cell.value
            if limit in (None, ""):
                limit = 1
                limit_cell.value = limit
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 6:
                raise ValueError(
                    f"Guest List row {row_number} Invitation Party Limit must be a whole number from 1 to 6."
                )
            guest_count += 1

        if not 1 <= guest_count <= MAX_INVITATIONS:
            raise ValueError(f"Guest List must contain between 1 and {MAX_INVITATIONS} invitees.")
        _save_private_workbook(workbook, output_path)
        return guest_count
    finally:
        workbook.close()


def _save_private_workbook(workbook, output_path):
    _private_directory(output_path.parent)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".invite-prep-", suffix=".xlsx", dir=output_path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        workbook.save(temporary_path)
        temporary_path.chmod(0o600)
        os.link(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _convert_workbook(input_path, output_path):
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite the invite JSON: {output_path}")
    workbook, worksheet, header_row, columns = _load_guest_sheet(input_path)
    try:
        required = (ID_HEADER.casefold(), LIMIT_HEADER.casefold())
        if any(header not in columns for header in required):
            raise ValueError("Run the 'prepare' command first to add Invite ID and Invitation Party Limit columns.")
        first_column = columns["first name"]
        last_column = columns["last name"]
        id_column = columns[ID_HEADER.casefold()]
        limit_column = columns[LIMIT_HEADER.casefold()]
        invitations = []
        seen_ids = set()

        for row_number in range(header_row + 1, worksheet.max_row + 1):
            name = _guest_name(worksheet, row_number, first_column, last_column)
            if not name:
                continue
            guest_id = str(worksheet.cell(row_number, id_column).value or "").strip()
            try:
                guest_id = str(uuid.UUID(guest_id))
            except ValueError as error:
                raise ValueError(f"Guest List row {row_number} needs a valid Invite ID; run 'prepare' first.") from error
            if guest_id in seen_ids:
                raise ValueError(f"Guest List contains a duplicate Invite ID at row {row_number}.")
            seen_ids.add(guest_id)
            limit = worksheet.cell(row_number, limit_column).value
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 6:
                raise ValueError(
                    f"Guest List row {row_number} Invitation Party Limit must be a whole number from 1 to 6."
                )
            invitations.append(
                {
                    "guestId": guest_id,
                    "name": name,
                    "maxPartySize": limit,
                }
            )

        if not 1 <= len(invitations) <= MAX_INVITATIONS:
            raise ValueError(f"Guest List must contain between 1 and {MAX_INVITATIONS} invitees.")
        descriptor = _reserve_private_file(output_path)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(invitations, output, ensure_ascii=False, indent=2)
            output.write("\n")
        return len(invitations)
    finally:
        workbook.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare", help="Make a private workbook copy with stable invite IDs.")
    prepare.add_argument("--workbook", required=True, type=Path)
    prepare.add_argument("--output-workbook", required=True, type=Path)
    convert = subparsers.add_parser("convert", help="Create minimal JSON from a prepared workbook.")
    convert.add_argument("--workbook", required=True, type=Path)
    convert.add_argument("--output-json", required=True, type=Path)
    args = parser.parse_args()

    try:
        if args.command == "prepare":
            count = _prepare_workbook(args.workbook, args.output_workbook)
            print(f"Prepared {count} invitee row(s); workbook copy saved privately to {args.output_workbook}.")
            print("Review Invitation Party Limit in the copy; existing RSVP party size is not an invitation limit.")
        else:
            count = _convert_workbook(args.workbook, args.output_json)
            print(f"Created private seed JSON for {count} invitee(s): {args.output_json}")
            print("Only invite ID, name, and authorized party-size limit are included.")
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Invite preparation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
