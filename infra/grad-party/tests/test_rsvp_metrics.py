import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rsvp_metrics


class RsvpMetricsTests(unittest.TestCase):
    def test_summarize_reports_counts_without_returning_guest_details(self):
        items = [
            {
                "rsvpStatus": "attending",
                "partySize": 3,
                "maxPartySize": 4,
                "emailVerified": True,
                "dietaryNotes": "Vegetarian",
                "musicRequestsOptIn": True,
                "musicRequests": [
                    {"songName": "Song 1", "artist": "Artist"},
                    {"songName": "Song 2", "artist": "Artist"},
                ],
            },
            {
                "rsvpStatus": "declined",
                "partySize": 0,
                "maxPartySize": 1,
                "emailVerified": False,
                "pendingEmail": "guest@example.net",
            },
            {"maxPartySize": 2},
        ]

        report = rsvp_metrics.summarize(items)

        self.assertEqual(report["active_invitations"], 3)
        self.assertEqual(report["responses_received"], 2)
        self.assertEqual(report["responses_pending"], 1)
        self.assertEqual(report["response_rate_percent"], 66.7)
        self.assertEqual(report["attending_invitations"], 1)
        self.assertEqual(report["declined_invitations"], 1)
        self.assertEqual(report["attending_headcount_including_invitees"], 3)
        self.assertEqual(report["maximum_invited_capacity"], 7)
        self.assertEqual(report["verified_email_count_among_responses"], 1)
        self.assertEqual(report["pending_email_verifications"], 1)
        self.assertEqual(report["attending_guests_with_dietary_or_accessibility_notes"], 1)
        self.assertEqual(report["attending_guests_requesting_music"], 1)
        self.assertEqual(report["total_song_requests"], 2)
        self.assertNotIn("guest@example.net", str(report))
        self.assertNotIn("Vegetarian", str(report))

    def test_empty_table_returns_zero_metrics(self):
        report = rsvp_metrics.summarize([])
        self.assertEqual(report["active_invitations"], 0)
        self.assertEqual(report["response_rate_percent"], 0.0)
        self.assertEqual(report["attending_headcount_including_invitees"], 0)


if __name__ == "__main__":
    unittest.main()
