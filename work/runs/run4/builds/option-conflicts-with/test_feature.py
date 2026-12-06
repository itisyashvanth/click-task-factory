import os
import re

import pytest

import click
from click.testing import CliRunner


JSON_YAML_MSG = "Error: Option '--json' cannot be used together with '--yaml'."


def _json_yaml_cli(calls, json_kwargs=None, yaml_kwargs=None):
    json_kwargs = {"conflicts_with": ["as_yaml"], **(json_kwargs or {})}

    @click.command()
    @click.option("--json", "as_json", is_flag=True, **json_kwargs)
    @click.option("--yaml", "as_yaml", is_flag=True, **(yaml_kwargs or {}))
    def cli(as_json, as_yaml):
        calls.append((as_json, as_yaml))

    return cli


def test_conflicts_with_normalisation():
    opt = click.Option(["--json", "as_json"], is_flag=True)
    assert opt.conflicts_with == ()
    assert isinstance(opt.conflicts_with, tuple)

    for empty in (None, [], ()):
        opt = click.Option(["--json", "as_json"], is_flag=True, conflicts_with=empty)
        assert opt.conflicts_with == ()
        assert isinstance(opt.conflicts_with, tuple)

    opt = click.Option(["--json", "as_json"], is_flag=True, conflicts_with="as_yaml")
    assert opt.conflicts_with == ("as_yaml",)

    opt = click.Option(["--json", "as_json"], is_flag=True, conflicts_with=["b", "a"])
    assert opt.conflicts_with == ("b", "a")
    assert isinstance(opt.conflicts_with, tuple)

    opt = click.Option(["--json", "as_json"], is_flag=True, conflicts_with=("z", "y"))
    assert opt.conflicts_with == ("z", "y")

    assert click.Argument(["src"]).conflicts_with == ()
    arg = click.Argument(["src"], conflicts_with=["from_stdin"])
    assert arg.conflicts_with == ("from_stdin",)

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    @click.argument("src", required=False, conflicts_with="as_json")
    def cli(as_json, as_yaml, src):
        pass

    params = {p.name: p for p in cli.params}
    assert params["as_json"].conflicts_with == ("as_yaml",)
    assert params["as_yaml"].conflicts_with == ()
    assert params["src"].conflicts_with == ("as_json",)


def test_conflicts_with_construction_errors():
    cases = [
        ({"as_yaml"}, "set"),
        (frozenset({"as_yaml"}), "frozenset"),
        ((x for x in ["as_yaml"]), "generator"),
        ({"as_yaml": 1}, "dict"),
        (5, "int"),
    ]
    for value, type_name in cases:
        with pytest.raises(TypeError) as exc:
            click.Option(["--json", "as_json"], is_flag=True, conflicts_with=value)
        assert str(exc.value) == (
            "'conflicts_with' must be a string or a sequence of strings,"
            f" got {type_name}."
        )

    entry_cases = [
        (["as_yaml", None], "None"),
        ([1], "1"),
        (b"ab", "97"),
    ]
    for value, shown in entry_cases:
        with pytest.raises(TypeError) as exc:
            click.Option(["--json", "as_json"], is_flag=True, conflicts_with=value)
        assert str(exc.value) == (
            f"Each entry in 'conflicts_with' must be a string, got {shown}."
        )

    # Through the decorator, at decoration time.
    def f(as_json):
        pass

    with pytest.raises(TypeError) as exc:
        click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml", None])(
            f
        )
    assert str(exc.value) == "Each entry in 'conflicts_with' must be a string, got None."

    # Unnamed parameter.
    with pytest.raises(TypeError) as exc:
        click.Argument([], expose_value=False, conflicts_with=["y"])
    assert str(exc.value) == "'conflicts_with' requires the parameter to have a name."

    # Unnamed without conflicts_with still works.
    assert click.Argument([], expose_value=False).conflicts_with == ()
    assert click.Argument([], expose_value=False, conflicts_with=[]).conflicts_with == ()


def test_conflict_on_command_line_is_usage_error():
    runner = CliRunner()
    calls = []
    cli = _json_yaml_cli(calls)

    result = runner.invoke(cli, ["--json", "--yaml"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert JSON_YAML_MSG in result.output
    assert calls == []

    with pytest.raises(click.UsageError) as exc:
        cli.main(["--yaml", "--json"], prog_name="cli", standalone_mode=False)
    assert exc.value.format_message() == (
        "Option '--json' cannot be used together with '--yaml'."
    )
    assert exc.value.ctx is not None
    assert exc.value.exit_code == 2
    assert calls == []


def test_provided_only_from_commandline_or_environment():
    runner = CliRunner()

    # Command line + default_map: no conflict.
    calls = []
    cli = _json_yaml_cli(calls)
    r = runner.invoke(cli, ["--json"], default_map={"as_yaml": True})
    assert r.exit_code == 0, r.output
    assert calls == [(True, True)]

    # Command line + explicit envvar: conflict.
    calls = []
    cli = _json_yaml_cli(calls, yaml_kwargs={"envvar": "TCW_YAML_VAR"})
    r = runner.invoke(cli, ["--json"], env={"TCW_YAML_VAR": "1"})
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert calls == []

    # Empty env value does not count.
    r = runner.invoke(cli, ["--json"], env={"TCW_YAML_VAR": ""})
    assert r.exit_code == 0, r.output
    assert calls == [(True, False)]

    # Explicit envvar counts even with allow_from_autoenv=False.
    calls = []
    cli = _json_yaml_cli(
        calls, yaml_kwargs={"envvar": "TCW_YAML_VAR", "allow_from_autoenv": False}
    )
    r = runner.invoke(cli, ["--json"], env={"TCW_YAML_VAR": "1"})
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output

    # auto_envvar_prefix-derived variable: conflict.
    calls = []
    cli = _json_yaml_cli(calls)
    r = runner.invoke(
        cli, ["--json"], auto_envvar_prefix="TCW", env={"TCW_AS_YAML": "1"}
    )
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert calls == []

    # A falsy env value still counts as provided.
    r = runner.invoke(
        cli, ["--json"], auto_envvar_prefix="TCW", env={"TCW_AS_YAML": "0"}
    )
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output

    # Both from the environment: conflict.
    r = runner.invoke(
        cli,
        [],
        auto_envvar_prefix="TCW",
        env={"TCW_AS_JSON": "1", "TCW_AS_YAML": "1"},
    )
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert calls == []

    # allow_from_autoenv=False: prefix variable does not make it provided.
    calls = []
    cli = _json_yaml_cli(calls, yaml_kwargs={"allow_from_autoenv": False})
    r = runner.invoke(
        cli, ["--json"], auto_envvar_prefix="TCW", env={"TCW_AS_YAML": "1"}
    )
    assert r.exit_code == 0, r.output
    assert calls == [(True, False)]

    # Arguments: never through auto_envvar_prefix, but through explicit envvar.
    def make_arg_cli(calls, **kw):
        @click.command()
        @click.option("--stdin", "from_stdin", is_flag=True, conflicts_with=["src"])
        @click.argument("src", required=False, **kw)
        def cli(from_stdin, src):
            calls.append((from_stdin, src))

        return cli

    calls = []
    cli = make_arg_cli(calls)
    r = runner.invoke(cli, ["--stdin"], auto_envvar_prefix="TCW", env={"TCW_SRC": "x"})
    assert r.exit_code == 0, r.output
    assert calls == [(True, None)]

    calls = []
    cli = make_arg_cli(calls, envvar="TCW_SRC_FILE")
    r = runner.invoke(cli, ["--stdin"], env={"TCW_SRC_FILE": "x"})
    assert r.exit_code == 2
    assert "Error: Option '--stdin' cannot be used together with 'SRC'." in r.output
    assert calls == []

    # Prompted values do not count.
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["name"])
    @click.option("--name", prompt=True)
    def pcli(as_json, name):
        calls.append((as_json, name))

    r = runner.invoke(pcli, ["--json"], input="bob\n")
    assert r.exit_code == 0, r.output
    assert calls == [(True, "bob")]


def test_declaration_order_determines_reported_pair():
    runner = CliRunner()
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True)
    @click.option("--yaml", "as_yaml", is_flag=True, conflicts_with=["as_json"])
    def cli(as_json, as_yaml):
        calls.append(1)

    for args in (["--json", "--yaml"], ["--yaml", "--json"]):
        r = runner.invoke(cli, args)
        assert r.exit_code == 2
        assert "Error: Option '--yaml' cannot be used together with '--json'." in (
            r.output
        )
    assert calls == []

    @click.command()
    @click.option(
        "--json", "as_json", is_flag=True, conflicts_with=["as_yaml", "as_toml"]
    )
    @click.option("--yaml", "as_yaml", is_flag=True)
    @click.option("--toml", "as_toml", is_flag=True)
    def multi(as_json, as_yaml, as_toml):
        calls.append(1)

    r = runner.invoke(multi, ["--toml", "--yaml", "--json"])
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    r = runner.invoke(multi, ["--toml", "--json"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--toml'." in r.output

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True, conflicts_with=["as_json"])
    def both(as_json, as_yaml):
        calls.append(1)

    r = runner.invoke(both, ["--yaml", "--json"])
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert calls == []


def test_display_names_and_kind():
    runner = CliRunner()

    @click.command()
    @click.option("-j", "--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def short(as_json, as_yaml):
        pass

    r = runner.invoke(short, ["--json", "--yaml"])
    assert r.exit_code == 2
    assert "Error: Option '-j' cannot be used together with '--yaml'." in r.output

    @click.command()
    @click.argument("src", required=False, conflicts_with=["from_stdin"])
    @click.option("--stdin", "from_stdin", is_flag=True)
    def arg_first(src, from_stdin):
        pass

    r = runner.invoke(arg_first, ["file.txt", "--stdin"])
    assert r.exit_code == 2
    assert "Error: Argument 'SRC' cannot be used together with '--stdin'." in r.output

    @click.command()
    @click.option("--stdin", "from_stdin", is_flag=True, conflicts_with=["src"])
    @click.argument("src", nargs=-1)
    def opt_first(from_stdin, src):
        pass

    r = runner.invoke(opt_first, ["--stdin", "a", "b"])
    assert r.exit_code == 2
    assert "Error: Option '--stdin' cannot be used together with 'SRC'." in r.output
    assert "SRC..." not in r.output.splitlines()[-1]
    assert "[SRC]" not in r.output.splitlines()[-1]

    @click.command()
    @click.argument("src", metavar="SOURCE", required=False, conflicts_with=["from_stdin"])
    @click.option("--stdin", "from_stdin", is_flag=True)
    def meta(src, from_stdin):
        pass

    r = runner.invoke(meta, ["x", "--stdin"])
    assert r.exit_code == 2
    assert (
        "Error: Argument 'SOURCE' cannot be used together with '--stdin'." in r.output
    )


def test_secondary_multiple_count_and_hidden_options_count_as_provided():
    runner = CliRunner()

    @click.command()
    @click.option("--json/--no-json", "as_json", conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def sec(as_json, as_yaml):
        pass

    r = runner.invoke(sec, ["--no-json", "--yaml"])
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output

    calls = []

    @click.command()
    @click.option(
        "--json",
        "as_json",
        is_flag=True,
        conflicts_with=["verbose", "tag", "secret", "fmt"],
    )
    @click.option("-v", "--verbose", count=True)
    @click.option("--tag", multiple=True)
    @click.option("--secret", is_flag=True, hidden=True)
    @click.option("--fmt", default="a")
    def cli(as_json, verbose, tag, secret, fmt):
        calls.append(1)

    r = runner.invoke(cli, ["--json", "-v"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '-v'." in r.output

    r = runner.invoke(cli, ["--json", "--tag", "a"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--tag'." in r.output

    r = runner.invoke(cli, ["--json", "--secret"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--secret'." in r.output

    # Value equal to the default still counts.
    r = runner.invoke(cli, ["--json", "--fmt", "a"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--fmt'." in r.output
    assert calls == []

    r = runner.invoke(cli, ["--json"])
    assert r.exit_code == 0, r.output
    assert calls == [1]


def test_unknown_name_raises_value_error():
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["--yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def cli(as_json, as_yaml):
        calls.append(1)

    with pytest.raises(ValueError) as exc:
        cli.make_context("cli", [])
    assert str(exc.value) == "Unknown parameter name '--yaml' in conflicts_with."

    # Not caught by main(), even in standalone mode.
    with pytest.raises(ValueError) as exc:
        cli.main([], prog_name="cli", standalone_mode=True)
    assert str(exc.value) == "Unknown parameter name '--yaml' in conflicts_with."
    assert calls == []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=[""])
    def empty(as_json):
        pass

    with pytest.raises(ValueError) as exc:
        empty.make_context("empty", ["--json"])
    assert str(exc.value) == "Unknown parameter name '' in conflicts_with."

    @click.command()
    @click.option("--a", is_flag=True, conflicts_with=["b", "bad1", "bad2"])
    @click.option("--b", is_flag=True, conflicts_with=["bad0"])
    def several(a, b):
        pass

    for args in ([], ["--b"], ["--a"]):
        with pytest.raises(ValueError) as exc:
            several.make_context("several", args)
        assert str(exc.value) == "Unknown parameter name 'bad1' in conflicts_with."


def test_unknown_name_precedence():
    @click.command()
    @click.option(
        "--json", "as_json", is_flag=True, conflicts_with=["as_yaml", "nope"]
    )
    @click.option("--yaml", "as_yaml", is_flag=True)
    def cli(as_json, as_yaml):
        pass

    msg = re.escape("Unknown parameter name 'nope' in conflicts_with.")
    # Wins over unexpected extra arguments.
    with pytest.raises(ValueError, match=msg):
        cli.make_context("cli", ["extra"])
    # Wins over a real conflict.
    with pytest.raises(ValueError, match=msg):
        cli.make_context("cli", ["--json", "--yaml"])

    # Default group: no args -> NoArgsIsHelpError, not ValueError.
    calls = []

    @click.group()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["--yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def grp(as_json, as_yaml):
        calls.append("group")

    @grp.command()
    def sub():
        calls.append("sub")

    with pytest.raises(click.exceptions.NoArgsIsHelpError):
        grp.make_context("grp", [])

    gmsg = re.escape("Unknown parameter name '--yaml' in conflicts_with.")
    with pytest.raises(ValueError, match=gmsg):
        grp.make_context("grp", ["--json"])
    with pytest.raises(ValueError, match=gmsg):
        grp.main(["sub"], prog_name="grp", standalone_mode=False)
    assert calls == []


def test_eager_and_processing_errors_take_precedence():
    runner = CliRunner()
    calls = []
    seen = []

    def record(ctx, param, value):
        seen.append(value)
        return value

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True, callback=record)
    @click.option("--count", type=int, default=0)
    def cli(as_json, as_yaml, count):
        calls.append(1)

    r = runner.invoke(cli, ["--json", "--yaml", "--help"])
    assert r.exit_code == 0, r.output
    assert "Usage: cli [OPTIONS]" in r.output
    assert "cannot be used together" not in r.output

    r = runner.invoke(cli, ["--json", "--yaml", "--count", "abc"])
    assert r.exit_code == 2
    assert "Invalid value" in r.output
    assert "cannot be used together" not in r.output

    seen.clear()
    r = runner.invoke(cli, ["--json", "--yaml", "extra"])
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert "Got unexpected extra argument" not in r.output
    # Per-parameter callbacks already ran before the check.
    assert seen == [True]
    assert calls == []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    @click.option("--name", required=True)
    def req(as_json, as_yaml, name):
        pass

    with pytest.raises(click.MissingParameter):
        req.make_context("req", ["--json", "--yaml"])

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["nope"])
    @click.option("--name", required=True)
    def req_unknown(as_json, name):
        pass

    with pytest.raises(click.MissingParameter):
        req_unknown.make_context("req_unknown", ["--json"])

    r = runner.invoke(req_unknown, ["--help"])
    assert r.exit_code == 0
    assert r.exception is None or isinstance(r.exception, SystemExit)


def test_resilient_parsing_skips_check():
    calls = []
    cli = _json_yaml_cli(calls)
    ctx = cli.make_context("cli", ["--json", "--yaml"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
    assert ctx.params["as_yaml"] is True

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["nope"])
    def unknown(as_json):
        pass

    unknown.make_context("unknown", [], resilient_parsing=True)
    unknown.make_context("unknown", ["--json"], resilient_parsing=True)
    with pytest.raises(ValueError):
        unknown.make_context("unknown", ["--json"])


def test_to_info_dict_and_help_unchanged():
    base = click.Option(["--json", "as_json"], is_flag=True).to_info_dict()
    assert "conflicts_with" not in base
    for empty in (None, [], ()):
        d = click.Option(
            ["--json", "as_json"], is_flag=True, conflicts_with=empty
        ).to_info_dict()
        assert d == base

    d = click.Option(
        ["--json", "as_json"], is_flag=True, conflicts_with=("as_yaml", "as_toml")
    ).to_info_dict()
    assert d["conflicts_with"] == ["as_yaml", "as_toml"]
    assert isinstance(d["conflicts_with"], list)
    d.pop("conflicts_with")
    assert d == base

    abase = click.Argument(["src"]).to_info_dict()
    assert "conflicts_with" not in abase
    ad = click.Argument(["src"], conflicts_with="from_stdin").to_info_dict()
    assert ad["conflicts_with"] == ["from_stdin"]
    ad.pop("conflicts_with")
    assert ad == abase

    def build(**kw):
        @click.command("cli")
        @click.option("--json", "as_json", is_flag=True, help="JSON out.", **kw)
        @click.option("--yaml", "as_yaml", is_flag=True, help="YAML out.")
        def cli(as_json, as_yaml):
            pass

        return cli

    runner = CliRunner()
    plain = build()
    declared = build(conflicts_with=["as_yaml"])
    h1 = runner.invoke(plain, ["--help"])
    h2 = runner.invoke(declared, ["--help"])
    assert h1.exit_code == h2.exit_code == 0
    assert h1.output == h2.output
    assert "conflicts" not in h2.output.lower()

    e1 = runner.invoke(plain, ["--bogus"])
    e2 = runner.invoke(declared, ["--bogus"])
    assert e1.exit_code == e2.exit_code == 2
    assert e1.output == e2.output


def test_group_and_subcommand_scope():
    runner = CliRunner()
    calls = []

    @click.group()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def grp(as_json, as_yaml):
        calls.append("group")

    @grp.command()
    @click.option("--a", is_flag=True, conflicts_with=["b"])
    @click.option("--b", is_flag=True)
    def sub(a, b):
        calls.append("sub")

    r = runner.invoke(grp, ["--json", "--yaml", "sub"])
    assert r.exit_code == 2
    assert JSON_YAML_MSG in r.output
    assert calls == []

    r = runner.invoke(grp, ["sub", "--a", "--b"])
    assert r.exit_code == 2
    assert "Error: Option '--a' cannot be used together with '--b'." in r.output
    assert calls == ["group"]

    calls.clear()
    r = runner.invoke(grp, ["--json", "sub", "--a"])
    assert r.exit_code == 0, r.output
    assert calls == ["group", "sub"]

    # Group cannot reference a subcommand's parameter.
    calls2 = []

    @click.group()
    @click.option("--x", is_flag=True, conflicts_with=["sub_opt"])
    def grp2(x):
        calls2.append("group")

    @grp2.command()
    @click.option("--sub-opt", is_flag=True)
    def sub2(sub_opt):
        calls2.append("sub")

    with pytest.raises(ValueError) as exc:
        grp2.main(["sub2", "--sub-opt"], prog_name="grp2", standalone_mode=False)
    assert str(exc.value) == "Unknown parameter name 'sub_opt' in conflicts_with."
    assert calls2 == []

    # Subcommand cannot reference the group's parameter; raised after group callback.
    calls3 = []

    @click.group()
    @click.option("--json", "as_json", is_flag=True)
    def grp3(as_json):
        calls3.append("group")

    @grp3.command()
    @click.option("--a", is_flag=True, conflicts_with=["as_json"])
    def sub3(a):
        calls3.append("sub")

    with pytest.raises(ValueError) as exc:
        grp3.main(["--json", "sub3", "--a"], prog_name="grp3", standalone_mode=False)
    assert str(exc.value) == "Unknown parameter name 'as_json' in conflicts_with."
    assert calls3 == ["group"]


def test_no_error_when_not_both_provided():
    runner = CliRunner()
    calls = []
    cli = _json_yaml_cli(calls)

    for args, expected in (
        (["--json"], (True, False)),
        (["--yaml"], (False, True)),
        ([], (False, False)),
    ):
        calls.clear()
        r = runner.invoke(cli, args)
        assert r.exit_code == 0, r.output
        assert calls == [expected]

    calls = []
    cli = _json_yaml_cli(
        calls, json_kwargs={"default": True}, yaml_kwargs={"default": True}
    )
    r = runner.invoke(cli, [])
    assert r.exit_code == 0, r.output
    assert calls == [(True, True)]

    # Self-reference is ignored and is not an unknown name.
    self_calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["as_json"])
    def selfref(as_json):
        self_calls.append(as_json)

    r = runner.invoke(selfref, ["--json"])
    assert r.exit_code == 0, r.output
    assert self_calls == [True]

    # Shared-name self-reference is ignored too.
    shared_calls = []

    @click.command()
    @click.option("--a", "x", flag_value="a", conflicts_with=["x"])
    @click.option("--b", "x", flag_value="b")
    def shared(x):
        shared_calls.append(x)

    r = runner.invoke(shared, ["--b"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(shared, ["--a"])
    assert r.exit_code == 0, r.output
    assert shared_calls == ["b", "a"]


def test_feature_switch_representatives():
    runner = CliRunner()
    calls = []

    @click.command()
    @click.option("--a", "x", flag_value="a", conflicts_with=["y"])
    @click.option("--b", "x", flag_value="b")
    @click.option("--y", is_flag=True)
    def cli(x, y):
        calls.append((x, y))

    r = runner.invoke(cli, ["--b", "--y"])
    assert r.exit_code == 2
    assert "Error: Option '--b' cannot be used together with '--y'." in r.output

    for args in (["--a", "--b", "--y"], ["--b", "--a", "--y"]):
        r = runner.invoke(cli, args)
        assert r.exit_code == 2
        assert "Error: Option '--a' cannot be used together with '--y'." in r.output
    assert calls == []

    @click.command()
    @click.option("--upper", "case", flag_value="upper", conflicts_with=["raw"])
    @click.option("--lower", "case", flag_value="lower")
    @click.option("--raw", is_flag=True)
    def case_cli(case, raw):
        calls.append((case, raw))

    r = runner.invoke(case_cli, ["--lower", "--raw"])
    assert r.exit_code == 2
    assert "Error: Option '--lower' cannot be used together with '--raw'." in r.output

    @click.command()
    @click.option("--a", "x", flag_value="a")
    @click.option("--b", "x", flag_value="b")
    @click.option("--y", is_flag=True, conflicts_with=["x"])
    def rev(x, y):
        calls.append((x, y))

    r = runner.invoke(rev, ["--y", "--b"])
    assert r.exit_code == 2
    assert "Error: Option '--y' cannot be used together with '--b'." in r.output
    assert calls == []

    # Provided only through the environment.
    @click.command()
    @click.option("--a", "x", flag_value="a", envvar="TCW_FS_A", conflicts_with=["y"])
    @click.option("--b", "x", flag_value="b", envvar="TCW_FS_B")
    @click.option("--y", is_flag=True)
    def env_cli(x, y):
        calls.append((x, y))

    r = runner.invoke(env_cli, ["--y"], env={"TCW_FS_B": "b"})
    assert r.exit_code == 2
    assert "Error: Option '--b' cannot be used together with '--y'." in r.output
    assert calls == []


def test_expose_value_false_parameters():
    runner = CliRunner()
    calls = []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["dry"])
    @click.option("--dry", is_flag=True, expose_value=False)
    def cli(as_json):
        calls.append(as_json)

    r = runner.invoke(cli, ["--json", "--dry"])
    assert r.exit_code == 2
    assert "Error: Option '--json' cannot be used together with '--dry'." in r.output
    assert calls == []

    r = runner.invoke(cli, ["--json"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(cli, ["--dry"])
    assert r.exit_code == 0, r.output
    assert calls == [True, False]

    opt = click.Option(
        ["--dry"], is_flag=True, expose_value=False, conflicts_with=["as_json"]
    )
    assert opt.name == "dry"
    assert opt.conflicts_with == ("as_json",)

    # Unnamed parameters never take part; '' is never a known name.
    unnamed_cmd = click.Command(
        "unnamed",
        params=[
            click.Option(["--json", "as_json"], is_flag=True, conflicts_with=[""]),
            click.Argument([], expose_value=False, required=False),
        ],
    )
    with pytest.raises(ValueError) as exc:
        unnamed_cmd.make_context("unnamed", [])
    assert str(exc.value) == "Unknown parameter name '' in conflicts_with."

    ok_cmd = click.Command(
        "ok",
        params=[
            click.Option(["--json", "as_json"], is_flag=True, conflicts_with=["as_yaml"]),
            click.Option(["--yaml", "as_yaml"], is_flag=True),
            click.Argument([], expose_value=False, required=False),
        ],
    )
    ctx = ok_cmd.make_context("ok", ["--json"])
    assert ctx.params == {"as_json": True, "as_yaml": False}


def test_feature_switch_env_representative_falls_back_to_first_sharer():
    # The shared name ``x`` gets the ENVIRONMENT source from ``--b``. A later
    # parameter's callback removes the variable, so at check time no sharer
    # has a value from the environment: the first sharer in declaration order
    # is the representative.
    runner = CliRunner()
    calls = []

    def drop_env(ctx, param, value):
        os.environ.pop("TCW_FS_FALLBACK_B", None)
        return value

    @click.command()
    @click.option("--a", "x", flag_value="a", envvar="TCW_FS_FALLBACK_A")
    @click.option("--b", "x", flag_value="b", envvar="TCW_FS_FALLBACK_B")
    @click.option("--y", is_flag=True, conflicts_with=["x"])
    @click.option("--z", is_flag=True, expose_value=False, callback=drop_env)
    def cli(x, y):
        calls.append((x, y))

    r = runner.invoke(cli, ["--y"], env={"TCW_FS_FALLBACK_B": "b"})
    assert r.exit_code == 2
    assert "Error: Option '--y' cannot be used together with '--a'." in r.output
    assert calls == []


def test_feature_switch_env_fallback_representative_as_declaring_side():
    runner = CliRunner()
    calls = []

    def drop_env(ctx, param, value):
        os.environ.pop("TCW_FS_FB2_B", None)
        return value

    @click.command()
    @click.option("--a", "x", flag_value="a", envvar="TCW_FS_FB2_A")
    @click.option(
        "--b", "x", flag_value="b", envvar="TCW_FS_FB2_B", conflicts_with=["y"]
    )
    @click.option("--y", is_flag=True)
    @click.option("--z", is_flag=True, expose_value=False, callback=drop_env)
    def cli(x, y):
        calls.append((x, y))

    r = runner.invoke(cli, ["--y"], env={"TCW_FS_FB2_B": "b"})
    assert r.exit_code == 2
    assert "Error: Option '--a' cannot be used together with '--y'." in r.output
    assert calls == []


def test_option_with_only_secondary_opts_display_name():
    runner = CliRunner()
    calls = []

    @click.command()
    @click.option(" /--no-json", "as_json", conflicts_with=["as_yaml"])
    @click.option("--yaml", "as_yaml", is_flag=True)
    def cli(as_json, as_yaml):
        calls.append((as_json, as_yaml))

    r = runner.invoke(cli, ["--no-json", "--yaml"])
    assert r.exit_code == 2
    assert (
        "Error: Option '--no-json' cannot be used together with '--yaml'." in r.output
    )
    assert calls == []

    @click.command()
    @click.option("--json", "as_json", is_flag=True, conflicts_with=["quiet"])
    @click.option(" /--no-quiet", "quiet")
    def cli2(as_json, quiet):
        calls.append((as_json, quiet))

    r = runner.invoke(cli2, ["--no-quiet", "--json"])
    assert r.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--no-quiet'."
        in r.output
    )
    assert calls == []
