"""22 déc. : oddspapi.py n'était pas rechargé après une mise en ligne ; l'ancien restait en mémoire (LNH et NBA en panne)."""
import ast
import pathlib

R = pathlib.Path(__file__).resolve().parent.parent


def test_tous_les_fichiers_de_l_app_sont_recharges():
    fn = next(n for n in ast.parse(R.joinpath("app.py").read_text(encoding="utf-8")).body
              if isinstance(n, ast.FunctionDef) and n.name == "_recharger_modules_modifies")
    liste = next(ast.literal_eval(n.iter) for n in ast.walk(fn) if isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple))
    hors_app = {"app", "robot", "nfl", "cloture"}      # nfl.py : ancien moteur ; cloture.py : tourne à part (GitHub Actions)
    assert set(liste) == {p.stem for p in R.glob("*.py")} - hors_app
    assert liste.index("oddspapi") < liste.index("equipes")
