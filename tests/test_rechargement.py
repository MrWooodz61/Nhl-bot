"""22 déc. : oddspapi.py n'était pas rechargé après une mise en ligne ; l'ancien restait en mémoire (LNH et NBA en panne)."""
import ast
import pathlib

R = pathlib.Path(__file__).resolve().parent.parent


def test_tous_les_fichiers_de_l_app_sont_recharges():
    fn = next(n for n in ast.parse(R.joinpath("app.py").read_text(encoding="utf-8")).body
              if isinstance(n, ast.FunctionDef) and n.name == "_recharger_modules_modifies")
    liste = next(ast.literal_eval(n.iter) for n in ast.walk(fn) if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple))
    hors_app = {"app", "robot", "nfl", "cloture", "surveille", "ecarts"}      # nfl.py : ancien moteur ; cloture.py, surveille.py et ecarts.py : tournent à part (GitHub Actions)
    assert set(liste) == {p.stem for p in R.glob("*.py")} - hors_app
    assert liste.index("oddspapi") < liste.index("equipes")


def _charger(tmp_path, monkeypatch, noms):
    """La vraie fonction d'app.py, avec de petits modules au lieu de ceux de l'app."""
    import sys
    source = R.joinpath("app.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "_recharger_modules_modifies")
    for n in ast.walk(fn):
        if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple):
            n.iter = ast.parse(repr(tuple(noms)), mode="eval").body
    espace = {}
    exec(compile(ast.fix_missing_locations(ast.Module([fn], [])), "app", "exec"), espace)
    monkeypatch.syspath_prepend(str(tmp_path)); monkeypatch.setattr(sys, "dont_write_bytecode", True)
    return espace["_recharger_modules_modifies"]


def test_changer_parallele_recharge_aussi_les_fonctions_de_cotes(tmp_path, monkeypatch):
    """27 déc. : parallele.py corrigé, mais nba_props/nfl_props/equipes gardaient l'ancienne enveloppe (correction sans effet)."""
    import importlib, os, sys
    p, q = tmp_path / "parallele.py", tmp_path / "equipes.py"
    vrais = {n: sys.modules.pop(n, None) for n in ("parallele", "equipes")}
    try:
        p.write_text("def deco(f):\n    return lambda: 'ancienne'\n"); q.write_text("import parallele\n@parallele.deco\ndef cotes():\n    pass\n")
        f = _charger(tmp_path, monkeypatch, ("parallele", "equipes"))
        importlib.invalidate_caches(); eq = importlib.import_module("equipes")
        f(); assert eq.cotes() == "ancienne"
        p.write_text("def deco(f):\n    return lambda: 'nouvelle'\n"); os.utime(p, (os.path.getmtime(p) + 5,) * 2)
        f(); assert sys.modules["equipes"].cotes() == "nouvelle"
        avant = sys.modules["equipes"].cotes
        f(); assert sys.modules["equipes"].cotes is avant          # rien n'a changé : aucun rechargement
        # comme en ligne maintenant : equipes marqué par l'ANCIENNE version de l'app (sans « _charge_avec »)
        del sys.modules["equipes"]._charge_avec; sys.modules["equipes"].cotes = lambda: "ancienne"
        f(); assert sys.modules["equipes"].cotes() == "nouvelle"
    finally:
        for n, m in vrais.items():
            sys.modules.pop(n, None)
            if m is not None:
                sys.modules[n] = m
