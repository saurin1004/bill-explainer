import bill_explainer


def test_package_imports():
    assert bill_explainer.__doc__


def test_cli_eval_checks_prints_table(capsys):
    from bill_explainer.cli import main

    main(["eval-checks", "--clean", "5", "--per-kind", "3"])
    out = capsys.readouterr().out
    assert "duplicate_charge" in out and "clean pairs with any flag: 0 of 5" in out
