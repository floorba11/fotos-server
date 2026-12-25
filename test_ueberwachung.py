"""Tests für ueberwachung.py: python3 -m unittest"""
import unittest
from unittest import mock

import ueberwachung as u

GUT = {"domain": "fotos.example.ch", "disk": "60", "storagebox": "40", "sicherung": "12"}


def probleme(status, website=True):
    return {t for t, p in u.bewerten(status, website).items() if p}


class Bewerten(unittest.TestCase):
    def test_alles_gut(self):
        self.assertEqual(probleme(GUT), set())

    def test_grenzen(self):
        self.assertEqual(probleme({**GUT, "disk": "84", "storagebox": "89", "sicherung": "30"}), set())
        self.assertEqual(probleme({**GUT, "disk": "85", "storagebox": "90", "sicherung": "31"}), {u.DISK, u.BOX, u.SICHERUNG})

    def test_nicht_messbar_ist_ein_problem(self):
        self.assertEqual(probleme({"domain": "x", "disk": ""}), {u.DISK, u.BOX, u.SICHERUNG})

    def test_website_weg(self):
        self.assertEqual(probleme(GUT, website=False), {u.WEBSITE})

    def test_server_weg_laesst_den_rest_offen(self):
        self.assertEqual(set(u.bewerten(None, False)), {u.SERVER})


class Website(unittest.TestCase):
    def pruefe(self, *antworten):
        with mock.patch.object(u, "run", side_effect=antworten) as run:
            return u.website_ok("fotos.example.ch", "192.0.2.1"), run

    def test_album_auf_der_startseite(self):
        self.assertTrue(self.pruefe((True, '<a href="/album/1">\n200 '))[0])

    def test_200_ohne_album_oder_fehler(self):
        self.assertFalse(self.pruefe((True, "<div>Lädt\n200 "))[0])
        self.assertFalse(self.pruefe((True, "Bad gateway\n502 "))[0])
        self.assertFalse(self.pruefe((False, ""))[0])

    def test_cloudflare_sperre_fragt_den_server_direkt(self):
        ok, run = self.pruefe((True, "Just a moment\n403 challenge"), (True, '<a href="/album/1">\n200 '))
        self.assertTrue(ok)
        self.assertIn("fotos.example.ch:443:192.0.2.1:443", run.call_args.args[0])


class Melden(unittest.TestCase):
    def test_eine_mail_pro_problem_und_eine_entwarnung(self):
        with mock.patch.object(u, "offene_issues", return_value={u.DISK: 7, u.BOX: 8}), \
                mock.patch.object(u, "oeffnen") as auf, mock.patch.object(u, "schliessen") as zu, mock.patch("builtins.print"):
            u.melden({u.DISK: "noch voll", u.BOX: None, u.SICHERUNG: "fehlt", u.WEBSITE: None})
        auf.assert_called_once_with(u.SICHERUNG, "fehlt")
        zu.assert_called_once_with(8)

    def test_fremde_issues_zaehlen_nicht(self):
        with mock.patch.object(u, "gh", return_value=[
            {"title": u.DISK, "number": 1, "user": {"login": "fremd"}},
            {"title": u.BOX, "number": 2, "user": {"login": u.BOT}},
        ]):
            self.assertEqual(u.offene_issues(), {u.BOX: 2})


if __name__ == "__main__":
    unittest.main()
