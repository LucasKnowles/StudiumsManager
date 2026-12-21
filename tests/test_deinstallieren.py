"""Deinstallation: Lernsets behalten oder löschen, Datenordner weg.

Starter, Hintergrund-Erinnerung und Schlüsselbund werden hier nicht angefasst (ersetzt), damit ein
Testlauf auf dem eigenen Rechner nichts an der echten Installation ändert.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import deinstallieren  # noqa: E402


@pytest.fixture
def umgebung(tmp_path, monkeypatch):
    daten = tmp_path / "daten"
    (daten / "Lernsets" / "Semester 3").mkdir(parents=True)
    (daten / "Lernsets" / "Mathe.LRNSET").write_text("set", encoding="utf-8")
    (daten / "Lernsets" / "Semester 3" / "CE30.lrnset").write_text("set", encoding="utf-8")
    (daten / "settings.json").write_text("{}", encoding="utf-8")
    (daten / "kalender.db").write_text("", encoding="utf-8")
    monkeypatch.setenv("STUDIENMANAGER_DATA_DIR", str(daten))
    aufrufe = []
    for name in ("hintergrund_entfernen", "starter_entfernen"):
        monkeypatch.setattr(deinstallieren, name, lambda n=name: aufrufe.append(n))
    monkeypatch.setattr(deinstallieren, "mail_passwort_loeschen", lambda d: aufrufe.append("mail"))
    monkeypatch.setattr(deinstallieren, "programm_laeuft", lambda: False)
    return tmp_path, daten, aufrufe


def test_lernsets_behalten(umgebung):
    tmp, daten, aufrufe = umgebung
    ziel = tmp / "Dokumente" / "Lernsets"
    rc = deinstallieren.main(["--ja", "--programmordner-behalten", "--lernsets", "behalten",
                              "--lernsets-ziel", str(ziel)])
    assert rc == 0
    assert not daten.exists()
    assert (ziel / "Mathe.LRNSET").read_text(encoding="utf-8") == "set"
    assert (ziel / "Semester 3" / "CE30.lrnset").exists()
    assert aufrufe == ["hintergrund_entfernen", "mail", "starter_entfernen"]


def test_ohne_rueckfrage_werden_lernsets_behalten(umgebung):
    tmp, daten, _ = umgebung
    ziel = tmp / "Ziel"
    ziel.mkdir()  # existiert schon: dann daneben „(2)“
    assert deinstallieren.main(["--ja", "--programmordner-behalten", "--lernsets-ziel", str(ziel)]) == 0
    assert (tmp / "Ziel (2)" / "Mathe.LRNSET").exists()
    assert not daten.exists()


def test_lernsets_loeschen(umgebung):
    tmp, daten, _ = umgebung
    ziel = tmp / "Ziel"
    assert deinstallieren.main(["--ja", "--programmordner-behalten", "--lernsets", "loeschen",
                                "--lernsets-ziel", str(ziel)]) == 0
    assert not daten.exists()
    assert not ziel.exists()


def test_eigener_lernset_ordner(umgebung):
    """Ein selbst gewählter Ordner bleibt beim Behalten unberührt, beim Löschen gehen nur die Lernsets."""
    tmp, daten, _ = umgebung
    eigen = tmp / "MeineLernsets"
    (eigen / "unter").mkdir(parents=True)
    (eigen / "unter" / "A.LRNSET").write_text("a", encoding="utf-8")
    (eigen / "Notizen.txt").write_text("bleibt", encoding="utf-8")
    (daten / "lernen-settings.json").write_text(json.dumps({"sets_dir": str(eigen)}), encoding="utf-8")
    assert deinstallieren.lernsets_finden(deinstallieren.lernset_ordner(str(daten))) == [str(eigen / "unter" / "A.LRNSET")]

    assert deinstallieren.main(["--ja", "--programmordner-behalten", "--lernsets", "loeschen"]) == 0
    assert not (eigen / "unter").exists()
    assert (eigen / "Notizen.txt").read_text(encoding="utf-8") == "bleibt"
    assert not daten.exists()


def test_abfrage(umgebung, monkeypatch):
    tmp, daten, _ = umgebung
    antworten = iter(["x", "l", "n"])  # ungültig, löschen, dann doch nicht deinstallieren
    monkeypatch.setattr("builtins.input", lambda _t="": next(antworten))
    assert deinstallieren.main(["--programmordner-behalten"]) == 1
    assert (daten / "Lernsets" / "Mathe.LRNSET").exists()  # nichts verändert

    antworten = iter(["behalten", "j", ""])
    monkeypatch.setattr("builtins.input", lambda _t="": next(antworten))
    assert deinstallieren.main(["--programmordner-behalten", "--lernsets-ziel", str(tmp / "Z")]) == 0
    assert (tmp / "Z" / "Mathe.LRNSET").exists()
    assert not daten.exists()


def test_liegt_in(tmp_path):
    assert deinstallieren.liegt_in(str(tmp_path / "a" / "b"), str(tmp_path / "a"))
    assert deinstallieren.liegt_in(str(tmp_path / "a"), str(tmp_path / "a"))
    assert not deinstallieren.liegt_in(str(tmp_path / "ab"), str(tmp_path / "a"))
