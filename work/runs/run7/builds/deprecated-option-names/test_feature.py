import inspect
import os
import subprocess
import sys

import pytest

import click
from click.testing import CliRunner


def W(name, repl):
    return f"DeprecationWarning: The option {name!r} is deprecated. Use {repl!r} instead."


def R(name, repl):
    return f"Option {name!r} is no longer supported. Use {repl!r} instead."


def _msg(exc_type, fn):
    with pytest.raises(exc_type) as ei:
        fn()
    return str(ei.value)


def test_option_attribute_storage_inference_and_info_dict():
    opt = click.Option(["--new-name"], deprecated_opts=("--old-name", "-o"))
    assert opt.deprecated_opts == ["--old-name", "-o"]
    assert isinstance(opt.deprecated_opts, list)
    assert opt.opts == ["--new-name"]
    assert opt.secondary_opts == []
    src = ["--x"]
    o2 = click.Option(["--y"], deprecated_opts=src)
    assert o2.deprecated_opts == ["--x"] and o2.deprecated_opts is not src
    gen = (s for s in ["--old"])
    assert click.Option(["--new"], deprecated_opts=gen).deprecated_opts == ["--old"]
    assert click.Option(["--a"]).deprecated_opts == []
    assert click.Option(["--a"], deprecated_opts=None).deprecated_opts == []
    assert click.Option(["--a"], deprecated_opts=[]).deprecated_opts == []
    assert click.Option(["-n"], deprecated_opts=["--old-name"]).name == "n"
    assert (
        click.Option(
            ["--new-name"], deprecated_opts=["--a-much-longer-old-name"]
        ).name
        == "new_name"
    )
    b = click.Option(["--s/--no-s"], deprecated_opts=["--yell"])
    assert b.opts == ["--s"] and b.secondary_opts == ["--no-s"]
    params = inspect.signature(click.Option.__init__).parameters
    if "deprecated_opts" in params:
        assert params["deprecated_opts"].kind is inspect.Parameter.KEYWORD_ONLY
    assert opt.to_info_dict()["deprecated_opts"] == ["--old-name", "-o"]
    assert "deprecated_opts" not in click.Option(["--a"]).to_info_dict()
    assert "deprecated_opts" not in click.Option(
        ["--a"], deprecated_opts=[]
    ).to_info_dict()
    cmd = click.Command("c", params=[opt])
    info = cmd.to_info_dict(click.Context(cmd))
    assert info["params"][0]["deprecated_opts"] == ["--old-name", "-o"]


def test_validation_errors():
    def mk(d, decls=("--new-name",), **kw):
        return lambda: click.Option(list(decls), deprecated_opts=d, **kw)

    seq = "deprecated_opts must be a sequence of option strings, not "
    assert _msg(TypeError, mk("--old")) == seq + "a single string."
    assert _msg(TypeError, mk(5)) == seq + "int."
    assert _msg(TypeError, mk(object())) == seq + "object."
    ent = "deprecated_opts entries must be strings, not "
    assert _msg(TypeError, mk([None])) == ent + "NoneType."
    assert _msg(TypeError, mk([1])) == ent + "int."
    assert _msg(TypeError, mk(b"--old")) == ent + "int."

    def g1():
        yield None
        raise ValueError("boom")

    assert _msg(ValueError, mk(g1())) == "boom"

    def g2():
        yield "--a"
        raise TypeError("inner")

    assert _msg(TypeError, mk(g2())) == "inner"

    sec = "deprecated_opts entries cannot declare secondary names."
    assert _msg(TypeError, mk(["--a/--b"])) == sec
    assert _msg(TypeError, mk(["/debug"])) == sec
    assert _msg(TypeError, mk(["--a b/c"])) == sec
    for bad in ["--old=x", " --old", "--old name"]:
        assert _msg(TypeError, mk([bad])) == (
            f"deprecated_opts entry {bad!r} must not contain '=' or whitespace."
        )
    for bad in ["old", ""]:
        assert _msg(TypeError, mk([bad])) == (
            f"deprecated_opts entry {bad!r} must start with a prefix character."
        )
    for bad in ["-", "--", "+"]:
        assert _msg(TypeError, mk([bad])) == (
            f"deprecated_opts entry {bad!r} must have a name after the prefix."
        )
    assert click.Option(["--n"], deprecated_opts=["_old", "+w"]).deprecated_opts == [
        "_old",
        "+w",
    ]
    dup = "{!r} is already declared for this option."
    assert _msg(TypeError, mk(["--new-name"])) == dup.format("--new-name")
    assert _msg(
        TypeError, mk(["--no-s"], decls=["--s/--no-s"])
    ) == dup.format("--no-s")
    assert _msg(TypeError, mk(["--o", "--o"])) == dup.format("--o")


def test_validation_order_and_primary_name_requirement():
    prim = (
        "deprecated_opts requires the option to declare at least one primary "
        "option name."
    )
    assert (
        _msg(
            TypeError,
            lambda: click.Option(["verbose", " /--no-x"], deprecated_opts=["--x"]),
        )
        == prim
    )
    assert (
        _msg(
            TypeError,
            lambda: click.Option([], expose_value=False, deprecated_opts=["--x"]),
        )
        == prim
    )
    assert _msg(
        TypeError,
        lambda: click.Option(["verbose", " /--no-x"], deprecated_opts=["--no-x"]),
    ) == "'--no-x' is already declared for this option."
    click.Option(["verbose", " /--no-x"], deprecated_opts=[])
    click.Option([], expose_value=False, deprecated_opts=None)

    with pytest.raises(Exception) as base:
        click.Option([])

    class Boom:
        def __iter__(self):
            raise AssertionError("inspected")

    for d in (["old"], Boom()):
        with pytest.raises(Exception) as ei:
            click.Option([], deprecated_opts=d)
        assert type(ei.value) is type(base.value)
        assert str(ei.value) == str(base.value)

    if __debug__:
        with pytest.raises(Exception) as base2:
            click.Option(["--x"], count=True, multiple=True)
        with pytest.raises(Exception) as ei2:
            click.Option(["--x"], count=True, multiple=True, deprecated_opts=[None])
        assert type(ei2.value) is type(base2.value)
        assert str(ei2.value) == str(base2.value)


def test_validation_runs_under_python_O(tmp_path):
    script = (
        "import click\n"
        "out = [str(__debug__)]\n"
        "cases = [(['--new'], '--old'), (['--new'], [None]), (['--new'], ['old']),\n"
        "         (['--new'], 5), (['--new'], ['--new']),\n"
        "         (['verbose', ' /--no-x'], ['--x'])]\n"
        "for decls, d in cases:\n"
        "    try:\n"
        "        click.Option(decls, deprecated_opts=d)\n"
        "        out.append('OK')\n"
        "    except TypeError as e:\n"
        "        out.append(str(e))\n"
        "out.append(repr(click.Option(['--n'], deprecated_opts=('--o',)).deprecated_opts))\n"
        "print('\\n'.join(out))\n"
    )
    root = os.path.dirname(os.path.dirname(os.path.abspath(click.__file__)))
    env = dict(os.environ)
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-O", "-c", script],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines == [
        "False",
        "deprecated_opts must be a sequence of option strings, not a single string.",
        "deprecated_opts entries must be strings, not NoneType.",
        "deprecated_opts entry 'old' must start with a prefix character.",
        "deprecated_opts must be a sequence of option strings, not int.",
        "'--new' is already declared for this option.",
        "deprecated_opts requires the option to declare at least one primary "
        "option name.",
        "['--o']",
    ]


def test_parser_internals_storage_recording_and_collisions():
    from click.parser import _OptionParser

    obj = click.Option(["--new"])
    p = _OptionParser()
    p.add_option(obj, ["--new"], dest="new", deprecated_opts=["--old", "-o", "+w"])
    assert list(p._long_opt) == ["--new"]
    assert p._short_opt == {}
    assert "+" in p._opt_prefixes
    assert p.deprecated_opts_used == []
    res = p.parse_args(["--old", "a", "-o", "b", "--old=c", "+w", "d"])
    assert isinstance(res, tuple) and len(res) == 3
    assert res[0]["new"] == "d"
    assert p.deprecated_opts_used == [(obj, "--old"), (obj, "-o"), (obj, "+w")]
    p.parse_args(["--new", "x"])
    assert p.deprecated_opts_used == []

    p2 = _OptionParser()
    before = set(p2._opt_prefixes)
    with pytest.raises(ValueError) as ei:
        p2.add_option(obj, ["--new"], dest="new", deprecated_opts=["--ok", "old"])
    assert str(ei.value) == "Invalid start character for option (old)"
    assert "--new" not in p2._long_opt and p2._short_opt == {}
    assert p2._opt_prefixes == before
    with pytest.raises(click.NoSuchOption):
        p2.parse_args(["--ok", "x"])

    _OptionParser().add_option(obj, ["--n"], dest="n", deprecated_opts=["-"])

    a = click.Option(["--a"])
    b = click.Option(["--name"])
    for order in (0, 1):
        p3 = _OptionParser()
        calls = [
            lambda: p3.add_option(a, ["--a"], dest="a", deprecated_opts=["--name"]),
            lambda: p3.add_option(b, ["--name"], dest="name"),
        ]
        if order:
            calls.reverse()
        for c in calls:
            c()
        opts, _, _ = p3.parse_args(["--name", "x"])
        assert opts.get("name") == "x" and "a" not in opts
        assert p3.deprecated_opts_used == []
        with pytest.raises(click.NoSuchOption) as e:
            p3.parse_args(["--nam"])
        assert e.value.possibilities is not None
        assert list(p3._long_opt) == list(calls and p3._long_opt)

    ctx = click.Context(click.Command("c"), token_normalize_func=str.lower)
    p4 = _OptionParser(ctx)
    p4.add_option(a, ["--a"], dest="a", deprecated_opts=["--Old"])
    p4.add_option(b, ["--b"], dest="b", deprecated_opts=["--OLD"])
    opts, _, _ = p4.parse_args(["--OLD", "1", "--old", "2"])
    assert opts == {"b": "2"}
    assert p4.deprecated_opts_used == [(b, "--OLD")]


def test_parsing_forms_values_sources_and_prefixes():
    @click.command()
    @click.option("-v", "--verbose", is_flag=True)
    @click.option("--new-name", "-n", multiple=True, deprecated_opts=["--old-name", "-o"])
    @click.option("--shout/--no-shout", deprecated_opts=["--yell"])
    @click.option("-c", count=True, deprecated_opts=["-C"])
    @click.option("--pair", nargs=2, deprecated_opts=["--old-pair"])
    @click.option("--opt", is_flag=False, flag_value="FLAG", deprecated_opts=["--old-opt"])
    @click.option("--w", deprecated_opts=["+w"])
    @click.pass_context
    def cli(ctx, verbose, new_name, shout, c, pair, opt, w):
        click.echo(repr((verbose, new_name, shout, c, pair, opt, w)))
        for n in ("new_name", "shout", "c", "pair", "opt", "w"):
            click.echo(ctx.get_parameter_source(n).name)

    args = ["-n", "a", "--old-name", "b", "--old-name=c", "-od", "-vo", "e",
            "--yell", "-c", "-C", "-C", "--old-pair", "1", "2", "+w", "W",
            "--old-opt"]
    r = CliRunner().invoke(cli, args)
    assert r.exit_code == 0, r.output
    lines = r.stdout.splitlines()
    assert lines[0] == repr(
        (True, ("a", "b", "c", "d", "e"), True, 3, ("1", "2"), "FLAG", "W")
    )
    assert lines[1:] == ["COMMANDLINE"] * 6

    @click.command()
    @click.option("--new", deprecated_opts=["_old"])
    @click.argument("args", nargs=-1)
    def c2(new, args):
        click.echo(repr((new, args)))

    r = CliRunner().invoke(c2, ["_old", "x", "_"])
    assert r.exit_code == 0 and r.stdout == "('x', ('_',))\n"
    r = CliRunner().invoke(c2, ["_foo"])
    assert r.exit_code == 2 and "No such option" in r.stderr

    @click.group()
    @click.option("--g", deprecated_opts=["+g"])
    def grp(g):
        pass

    @grp.command()
    @click.argument("items", nargs=-1)
    def s(items):
        click.echo(repr(items))

    r = CliRunner().invoke(grp, ["+g", "1", "s", "+x"])
    assert r.exit_code == 0, r.output
    assert r.stdout == "('+x',)\n"

    ctx = cli.make_context("cli", ["+w", "1"])
    assert "+" in ctx._opt_prefixes


def test_warning_text_styling_order_and_count():
    @click.command()
    @click.option("-v", "--verbose", is_flag=True, deprecated_opts=["-x"])
    @click.option("--new-name", "-n", multiple=True, deprecated_opts=["--old-name", "-o"])
    @click.option("-q", "--quiet", is_flag=True, deprecated_opts=["--silent"])
    def cli(verbose, new_name, quiet):
        click.echo("CB")

    args = ["--old-name", "a", "-xo", "b", "--old-name", "c", "-n", "d", "--silent"]
    msgs = [
        W("--old-name", "--new-name"),
        W("-x", "-v"),
        W("-o", "--new-name"),
        W("--silent", "-q"),
    ]
    r = CliRunner().invoke(cli, args)
    assert r.exit_code == 0, r.output
    assert r.stderr == "".join(m + "\n" for m in msgs)
    assert r.output.index(msgs[-1]) < r.output.index("CB")
    r = CliRunner().invoke(cli, args, color=True)
    assert r.stderr == "".join(click.style(m, fg="red") + "\n" for m in msgs)
    r = CliRunner().invoke(cli, ["-v", "-n", "a", "--quiet"])
    assert r.exit_code == 0 and r.stderr == ""


def test_warning_timing_with_later_errors_and_parser_errors():
    def make(**kw):
        @click.command(**kw)
        @click.option("--new-name", deprecated_opts=["--old-name"])
        @click.option("--num", type=int, deprecated_opts=["--old-num"])
        def cli(new_name, num):
            click.echo("CB")

        return cli

    cli = make()
    w = W("--old-name", "--new-name")
    r = CliRunner().invoke(cli, ["--old-name", "x", "--help"])
    assert r.exit_code == 0
    assert "Usage:" in r.stdout and "--old-name" not in r.stdout
    assert r.stderr == w + "\n"
    r = CliRunner().invoke(cli, ["--old-num", "abc"])
    assert r.exit_code == 2
    assert r.stderr.startswith(W("--old-num", "--num") + "\n")
    assert "Invalid value" in r.stderr
    r = CliRunner().invoke(cli, ["--old-name", "x", "extra"])
    assert r.exit_code == 2
    assert r.stderr.startswith(w + "\n")
    assert r.stderr.endswith("Error: Got unexpected extra argument (extra)\n")
    r = CliRunner().invoke(cli, ["--old-name"])
    assert r.exit_code == 2
    assert "DeprecationWarning" not in r.stderr
    assert "Error: Option '--old-name' requires an argument." in r.stderr

    @click.command()
    @click.option("--new-name", deprecated_opts=["--old-name"])
    @click.option("--other", required=True)
    def req(new_name, other):
        pass

    r = CliRunner().invoke(req, ["--old-name", "x"])
    assert r.exit_code == 2
    assert r.stderr.startswith(w + "\n") and "Missing option '--other'" in r.stderr

    @click.command(context_settings={"token_normalize_func": str.lower})
    @click.option("--new-name", multiple=True, deprecated_opts=["--Old-Name"])
    def low(new_name):
        click.echo(repr(new_name))

    r = CliRunner().invoke(low, ["--OLD-NAME", "a", "--old-name", "b"])
    assert r.exit_code == 0 and r.stdout == "('a', 'b')\n"
    assert r.stderr == W("--Old-Name", "--new-name") + "\n"
    r = CliRunner().invoke(low, ["--OLD-NAME"])
    assert r.exit_code == 2 and "DeprecationWarning" not in r.stderr
    assert "Error: Option '--old-name' requires an argument." in r.stderr

    @click.group()
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
    def grp(verbose):
        pass

    @grp.command()
    @click.option("--n", type=int)
    def sub(n):
        pass

    r = CliRunner().invoke(grp, ["--old-g", "sub", "--n", "zz"])
    assert r.exit_code == 2
    assert r.stderr.startswith(W("--old-g", "--verbose") + "\n")
    assert "Invalid value" in r.stderr


def test_hidden_from_help_completion_suggestions_and_resilient(capsys):
    from click.shell_completion import ShellComplete

    @click.command()
    @click.option("--new-name", deprecated_opts=["--old-name"], help="h")
    @click.option("--req", required=True, deprecated_opts=["--old-req"])
    @click.option("--hid", hidden=True, deprecated_opts=["--old-hid"])
    def cli(new_name, req, hid):
        click.echo(repr(hid))

    ctx = click.Context(cli)
    rec = cli.params[0].get_help_record(ctx)
    assert "old" not in rec[0]
    r = CliRunner().invoke(cli, ["--help"])
    assert "old" not in r.stdout
    r = CliRunner().invoke(cli, [])
    assert "Missing option '--req'" in r.stderr and "old-req" not in r.output
    r = CliRunner().invoke(cli, ["--req", "1", "--old-hid", "z"])
    assert r.stdout == "'z'\n" and r.stderr == W("--old-hid", "--hid") + "\n"
    with pytest.raises(click.NoSuchOption) as ei:
        cli.main(["--req", "1", "--old-nam"], standalone_mode=False)
    poss = ei.value.possibilities or []
    assert not any("old" in p for p in poss)
    assert "--old-name" not in ei.value.format_message()

    capsys.readouterr()
    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")
    vals = [c.value for c in comp.get_completions([], "--")]
    assert "--new-name" in vals and not any("old" in v for v in vals)
    comp.get_completions(["--old-name", "x"], "--")
    assert capsys.readouterr().err == ""

    ctx = cli.make_context(
        "cli", ["--old-name", "x", "--nope"], resilient_parsing=True,
        reject_deprecated_opts=True,
    )
    assert ctx.get_deprecated_opts_used("new_name") == ["--old-name"]
    ctx = cli.make_context("cli", ["--old-name"], resilient_parsing=True)
    assert ctx.get_deprecated_opts_used("new_name") == []
    assert capsys.readouterr().err == ""


def test_deprecated_param_envvar_defaults_and_double_dash():
    @click.command()
    @click.option("--new-name", deprecated=True, deprecated_opts=["--old-name"])
    def dep(new_name):
        pass

    r = CliRunner().invoke(dep, ["--old-name", "x"])
    w = W("--old-name", "--new-name")
    assert r.exit_code == 0 and w in r.stderr
    assert "deprecated" in r.stderr.replace(w, "")

    @click.command()
    @click.option("--new-name", envvar="NEWN", deprecated_opts=["--old-name"])
    @click.option("--d", default="dv", deprecated_opts=["--old-d"])
    @click.pass_context
    def env(ctx, new_name, d):
        click.echo(repr((new_name, d, ctx.get_deprecated_opts_used("new_name"),
                         ctx.get_deprecated_opts_used("d"))))

    r = CliRunner(env={"NEWN": "e"}).invoke(env, [], reject_deprecated_opts=True)
    assert r.exit_code == 0 and r.stderr == ""
    assert r.stdout == repr(("e", "dv", [], [])) + "\n"

    @click.command()
    @click.option("--new-name", deprecated_opts=["--old-name"])
    def plain(new_name):
        pass

    r = CliRunner().invoke(plain, ["--", "--old-name"])
    assert r.exit_code == 2 and "DeprecationWarning" not in r.stderr
    assert "Got unexpected extra argument (--old-name)" in r.stderr


def test_group_reparse_and_warn_once_per_tree(capsys):
    @click.group()
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
    @click.option("--host", deprecated_opts=["--old-host"])
    def cli(verbose, host):
        pass

    @cli.command()
    def sub():
        pass

    wg = W("--old-g", "--verbose")
    r = CliRunner().invoke(cli, ["--", "--old-g"])
    assert r.exit_code == 2
    assert r.stderr.startswith(wg + "\n") and r.stderr.count("DeprecationWarning") == 1
    assert "No such command" in r.stderr
    r = CliRunner().invoke(cli, ["--", "--old-g"], standalone_mode=False)
    assert isinstance(r.exception, click.UsageError)
    assert r.exception.ctx.get_deprecated_opts_used("verbose") == ["--old-g"]
    r = CliRunner().invoke(cli, ["--old-g", "--", "--old-g"])
    assert r.exit_code == 2 and r.stderr.count("DeprecationWarning") == 1
    assert "No such command" in r.stderr
    r = CliRunner().invoke(cli, ["--", "--old-host"])
    assert "DeprecationWarning" not in r.stderr
    assert "Option '--old-host' requires an argument." in r.stderr

    seen = []

    @click.group(chain=True)
    def ch():
        pass

    @ch.command()
    @click.option("--new-s", deprecated_opts=["--old-s"])
    @click.pass_context
    def s(ctx, new_s):
        seen.append(ctx.get_deprecated_opts_used("new_s"))

    @ch.command()
    @click.option("--a", deprecated_opts=["--old"])
    def a(a):
        pass

    @ch.command()
    @click.option("--b", deprecated_opts=["--old"])
    def b(b):
        pass

    r = CliRunner().invoke(ch, ["s", "--old-s", "1", "s", "--old-s", "2"])
    assert r.exit_code == 0, r.output
    assert r.stderr == W("--old-s", "--new-s") + "\n"
    assert seen == [["--old-s"], ["--old-s"]]
    r = CliRunner().invoke(ch, ["a", "--old", "1", "b", "--old", "2"])
    assert r.stderr == W("--old", "--a") + "\n" + W("--old", "--b") + "\n"
    r2 = CliRunner().invoke(ch, ["a", "--old", "1"])
    assert r2.stderr == W("--old", "--a") + "\n"

    cmd = click.Command("c", params=[
        click.Option(["--new-name"], deprecated_opts=["--old-name"]),
        click.Option(["--x"], deprecated_opts=["--old-x"]),
    ])
    capsys.readouterr()
    ctx = cmd.make_context("c", ["--old-name", "1"])
    assert capsys.readouterr().err == W("--old-name", "--new-name") + "\n"
    cmd.parse_args(ctx, ["--old-name", "2", "--old-x", "3"])
    assert capsys.readouterr().err == W("--old-x", "--x") + "\n"
    assert ctx.get_deprecated_opts_used("new_name") == ["--old-name"]
    assert ctx.get_deprecated_opts_used("x") == ["--old-x"]

    ctx = click.Context(cmd, warn_deprecated_opts=False)
    cmd.parse_args(ctx, ["--old-name", "1"])
    assert capsys.readouterr().err == ""
    ctx.warn_deprecated_opts = True
    cmd.parse_args(ctx, ["--old-name", "1"])
    assert capsys.readouterr().err == W("--old-name", "--new-name") + "\n"
    ctx = click.Context(cmd, resilient_parsing=True)
    cmd.parse_args(ctx, ["--old-name", "1"])
    assert capsys.readouterr().err == ""
    ctx.resilient_parsing = False
    cmd.parse_args(ctx, ["--old-name", "1"])
    assert capsys.readouterr().err == W("--old-name", "--new-name") + "\n"


def test_warn_deprecated_opts_context_setting():
    cmd = click.Command("c")
    ctx = click.Context(cmd)
    assert ctx.warn_deprecated_opts is True and ctx.reject_deprecated_opts is False
    assert click.Context(cmd, warn_deprecated_opts=None).warn_deprecated_opts is True
    parent = click.Context(cmd, warn_deprecated_opts=0, reject_deprecated_opts=1)
    assert parent.warn_deprecated_opts is False
    assert parent.reject_deprecated_opts is True
    child = click.Context(cmd, parent=parent)
    assert child.warn_deprecated_opts is False and child.reject_deprecated_opts is True
    names = list(inspect.signature(click.Context.__init__).parameters)
    assert names[-3:] == ["show_default", "warn_deprecated_opts", "reject_deprecated_opts"]

    @click.group(context_settings={"warn_deprecated_opts": False})
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
    def cli(verbose):
        pass

    @cli.command(context_settings={"warn_deprecated_opts": True})
    @click.option("--new-s", deprecated_opts=["--old-s"])
    @click.pass_context
    def sub(ctx, new_s):
        click.echo(repr((new_s, ctx.parent.get_deprecated_opts_used("verbose"))))

    r = CliRunner().invoke(cli, ["--old-g", "sub", "--old-s", "y"])
    assert r.exit_code == 0, r.output
    assert r.stderr == W("--old-s", "--new-s") + "\n"
    assert r.stdout == repr(("y", ["--old-g"])) + "\n"

    @click.command()
    @click.option("--new-name", deprecated=True, deprecated_opts=["--old-name"])
    @click.pass_context
    def dep(ctx, new_name):
        click.echo(repr(ctx.get_deprecated_opts_used("new_name")))

    r = CliRunner().invoke(dep, ["--old-name", "x"], warn_deprecated_opts=False)
    assert r.exit_code == 0 and r.stdout == "['--old-name']\n"
    assert W("--old-name", "--new-name") not in r.stderr
    assert "deprecated" in r.stderr


def test_get_deprecated_opts_used_record():
    seen = {}

    def eager_cb(ctx, param, value):
        if value:
            seen["eager"] = ctx.get_deprecated_opts_used("new_name")
        return value

    @click.command()
    @click.option("--eager", is_flag=True, is_eager=True, callback=eager_cb)
    @click.option("--new-name", multiple=True, deprecated_opts=["--old-name"])
    @click.option("--upper", "mode", flag_value="upper", deprecated_opts=["--up"])
    @click.option("--lower", "mode", flag_value="lower", deprecated_opts=["--low"])
    @click.pass_context
    def cli(ctx, eager, new_name, mode):
        lst = ctx.get_deprecated_opts_used("mode")
        lst.append("zzz")
        seen["mode"] = ctx.get_deprecated_opts_used("mode")
        seen["nn"] = ctx.get_deprecated_opts_used("new_name")
        seen["missing"] = ctx.get_deprecated_opts_used("missing")

    r = CliRunner().invoke(
        cli, ["--eager", "--low", "--old-name", "a", "--up", "--old-name", "b"]
    )
    assert r.exit_code == 0, r.output
    assert seen == {
        "eager": ["--old-name"],
        "mode": ["--low", "--up"],
        "nn": ["--old-name"],
        "missing": [],
    }

    @click.command()
    @click.option("--new-name", deprecated_opts=["--old-name"])
    def plain(new_name):
        pass

    ctx = plain.make_context("plain", ["--old-name", "x"])
    with pytest.raises(click.BadOptionUsage):
        plain.parse_args(ctx, ["--old-name"])
    assert ctx.get_deprecated_opts_used("new_name") == ["--old-name"]
    plain.parse_args(ctx, ["--new-name", "y"])
    assert ctx.get_deprecated_opts_used("new_name") == []
    r = CliRunner().invoke(plain, ["--old-name", "x", "extra"], standalone_mode=False)
    assert isinstance(r.exception, click.UsageError)
    assert r.exception.ctx.get_deprecated_opts_used("new_name") == ["--old-name"]

    @click.group()
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
    def grp(verbose):
        pass

    @grp.command()
    @click.pass_context
    def sub(ctx):
        seen["sub"] = (
            ctx.get_deprecated_opts_used("verbose"),
            ctx.parent.get_deprecated_opts_used("verbose"),
        )

    r = CliRunner().invoke(grp, ["--old-g", "sub"])
    assert r.exit_code == 0, r.output
    assert seen["sub"] == ([], ["--old-g"])


def test_help_option_names_exclude_deprecated():
    def make():
        @click.command(context_settings={"help_option_names": ["-h", "--help"]})
        @click.option("--host", deprecated_opts=["-h"])
        def cli(host):
            click.echo(repr(host))

        return cli

    cli = make()
    ctx = cli.make_context("cli", [])
    assert cli.get_help_option_names(ctx) == ["--help"]
    r = CliRunner().invoke(make(), ["-h", "example.com"])
    assert r.exit_code == 0 and r.stdout == "'example.com'\n"
    assert r.stderr == W("-h", "--host") + "\n"
    r = CliRunner().invoke(make(), ["--help"])
    assert r.exit_code == 0 and "--help" in r.stdout
    assert "-h, --help" not in r.stdout

    c2 = make()
    ctx2 = click.Context(c2, help_option_names=["-h", "--help"])
    opt = c2.get_help_option(ctx2)
    assert opt.opts == ["--help"]
    ctx3 = click.Context(c2, help_option_names=["--help", "-?"])
    assert c2.get_help_option(ctx3) is opt

    @click.command()
    @click.option("--x", is_flag=True, deprecated_opts=["--help"])
    def nohelp(x):
        click.echo(repr(x))

    assert nohelp.get_help_option(click.Context(nohelp)) is None
    r = CliRunner().invoke(nohelp, ["--help"])
    assert r.exit_code == 0 and r.stdout == "True\n"
    assert r.stderr == W("--help", "--x") + "\n"


def test_reject_deprecated_opts():
    called = []

    def make(**cs):
        @click.command(context_settings=cs)
        @click.option("--verbose", is_flag=True, deprecated_opts=["-v"])
        @click.option("--new-name", deprecated_opts=["--old-name", "-o"])
        @click.option("--a", deprecated_opts=["--b"])
        @click.option("--b")
        def cli(verbose, new_name, a, b):
            called.append(True)

        return cli

    cli = make(reject_deprecated_opts=True)
    err = "Error: " + R("--old-name", "--new-name") + "\n"
    for args in (["--old-name", "x"], ["--old-name", "x", "--help"],
                 ["--old-name", "x", "extra"]):
        r = CliRunner().invoke(cli, args)
        assert r.exit_code == 2 and r.stderr.endswith(err)
        assert "DeprecationWarning" not in r.stderr and r.stdout == ""
    assert called == []
    r = CliRunner().invoke(cli, ["-vo", "value"])
    assert r.exit_code == 2 and r.stderr.endswith("Error: " + R("-v", "--verbose") + "\n")
    r = CliRunner().invoke(cli, ["--old-name"])
    assert "Option '--old-name' requires an argument." in r.stderr
    r = CliRunner().invoke(cli, ["--b", "z"])
    assert r.exit_code == 0 and called == [True]
    r = CliRunner().invoke(make(), ["--old-name", "x"], reject_deprecated_opts=True,
                           standalone_mode=False)
    exc = r.exception
    assert isinstance(exc, click.BadOptionUsage)
    assert exc.option_name == "--old-name"
    assert exc.ctx.get_deprecated_opts_used("new_name") == ["--old-name"]

    def make_group(root, subset):
        @click.group(context_settings=root)
        @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
        def g(verbose):
            pass

        @g.command(context_settings=subset)
        @click.option("--new-s", deprecated_opts=["--old-s"])
        def sub(new_s):
            pass

        return g

    g = make_group({}, {"reject_deprecated_opts": True})
    r = CliRunner().invoke(g, ["--old-g", "sub", "--old-s", "y"], standalone_mode=False)
    assert r.stderr == W("--old-g", "--verbose") + "\n"
    assert isinstance(r.exception, click.BadOptionUsage)
    assert r.exception.option_name == "--old-s"
    assert r.exception.ctx.command.name == "sub"
    g = make_group({"reject_deprecated_opts": True}, {})
    r = CliRunner().invoke(g, ["--old-g", "sub", "--old-s", "y"], standalone_mode=False)
    assert r.exception.option_name == "--old-g" and r.exception.ctx.command is g
    r = CliRunner().invoke(g, ["--", "--old-g"])
    assert r.exit_code == 2 and "No such command" not in r.stderr
    assert r.stderr.endswith("Error: " + R("--old-g", "--verbose") + "\n")
    assert "DeprecationWarning" not in r.stderr


def test_get_deprecated_opts_used_inherit():
    seen = {}

    @click.group()
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-g"])
    def cli(verbose):
        pass

    @cli.command()
    @click.option("--new-s", deprecated_opts=["--old-s"])
    @click.pass_context
    def sub(ctx, new_s):
        seen["sub"] = (
            ctx.get_deprecated_opts_used("verbose"),
            ctx.get_deprecated_opts_used("verbose", inherit=True),
            ctx.get_deprecated_opts_used("missing", inherit=True),
            ctx.get_deprecated_opts_used("new_s", inherit=True),
        )
        with pytest.raises(TypeError):
            ctx.get_deprecated_opts_used("verbose", True)

    @cli.command()
    @click.option("--verbose", is_flag=True, deprecated_opts=["--old-v"])
    @click.pass_context
    def shadow(ctx, verbose):
        seen["shadow"] = ctx.get_deprecated_opts_used("verbose", inherit=True)

    r = CliRunner().invoke(cli, ["--old-g", "sub", "--old-s", "y"])
    assert r.exit_code == 0, r.output
    assert seen["sub"] == ([], ["--old-g"], [], ["--old-s"])
    r = CliRunner().invoke(cli, ["--old-g", "shadow"])
    assert r.exit_code == 0, r.output
    assert seen["shadow"] == []

    @click.group(chain=True)
    def ch():
        pass

    @ch.command()
    @click.option("--xa", deprecated_opts=["--old-a"])
    def a(xa):
        pass

    @ch.command()
    @click.pass_context
    def b(ctx):
        seen["b"] = ctx.get_deprecated_opts_used("xa", inherit=True)

    r = CliRunner().invoke(ch, ["a", "--old-a", "1", "b"])
    assert r.exit_code == 0, r.output
    assert seen["b"] == []


def test_prompting_through_deprecated_name():
    @click.command()
    @click.option("--name", prompt=True, prompt_required=False, deprecated_opts=["--old-name"])
    @click.option("--other", is_flag=True)
    @click.pass_context
    def cli(ctx, name, other):
        src = ctx.get_parameter_source("name").name
        click.echo(f"{name}|{src}|{ctx.get_deprecated_opts_used('name')}")

    @click.command()
    @click.option("--name", prompt=True, prompt_required=False)
    @click.option("--other", is_flag=True)
    @click.pass_context
    def base(ctx, name, other):
        src = ctx.get_parameter_source("name").name
        click.echo(f"{name}|{src}|[]")

    w = W("--old-name", "--name")
    r = CliRunner().invoke(cli, ["--old-name", "x"])
    assert r.exit_code == 0 and "Name" not in r.stdout
    assert r.stdout == "x|COMMANDLINE|['--old-name']\n" and r.stderr == w + "\n"
    r = CliRunner().invoke(cli, ["--old-name=x"])
    assert r.stdout == "x|COMMANDLINE|['--old-name']\n"
    for args in (["--old-name"], ["--old-name", "--other"]):
        r = CliRunner().invoke(cli, args, input="y\n")
        assert r.exit_code == 0, r.output
        assert r.stdout.endswith("y|PROMPT|['--old-name']\n")
        assert "Name" in r.stdout and r.stderr == w + "\n"
        assert r.output.index(w) < r.output.index("Name")

    # Not given on the command line: prompting is exactly as today, which
    # for prompt_required=False means no prompt.
    r = CliRunner().invoke(cli, [], input="z\n")
    rb = CliRunner().invoke(base, [], input="z\n")
    assert r.exit_code == 0 and r.stderr == ""
    assert r.stdout == rb.stdout
    assert r.stdout == "None|DEFAULT|[]\n"

    c1 = cli.make_context("cli", ["--old-name"], resilient_parsing=True)
    c2 = cli.make_context("cli", ["--name"], resilient_parsing=True)
    assert c1.params["name"] == c2.params["name"]
    assert c1.get_parameter_source("name") == c2.get_parameter_source("name")
    assert c1.get_parameter_source("name") == click.core.ParameterSource.COMMANDLINE

    r = CliRunner().invoke(cli, ["--old-name"], input="y\n", reject_deprecated_opts=True)
    assert r.exit_code == 2 and "Name" not in r.output
    assert r.stderr.endswith("Error: " + R("--old-name", "--name") + "\n")

    @click.command()
    @click.option("--name", prompt=True, deprecated_opts=["--old-name"])
    def req(name):
        click.echo(name)

    r = CliRunner().invoke(req, ["--old-name"], input="y\n")
    assert r.exit_code == 2 and "Name" not in r.output
    assert "DeprecationWarning" not in r.stderr
    assert "Error: Option '--old-name' requires an argument." in r.stderr
